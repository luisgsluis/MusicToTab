"""Cliente del servidor oficial de MuScriptor.

El paquete/pesos se ejecutan en un proceso local independiente. Este módulo sólo habla con su
API HTTP y convierte el stream SSE a la forma bruta estable que consume el motor de notación.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import soundfile as sf
from mtt_core.jobs import InvalidInputError, RetryableError

MUSCRIPTOR_PACKAGE_VERSION = "0.3.0"
MUSCRIPTOR_IDENTITY_VERSION = "identity-continuity-1"
PIANO_TRANSCRIPTION_PACKAGE_VERSION = "0.0.6"
PIANO_TRANSCRIPTION_MODEL = "high-resolution-piano-crnn"
PIANO_TRANSCRIPTION_CHECKPOINT_MD5 = "22b961b77c1878239fec963362097045"

_INSTRUMENT_FAMILIES = {
    "acoustic_piano": "piano",
    "electric_piano": "piano",
    "acoustic_guitar": "guitar",
    "clean_electric_guitar": "guitar",
    "distorted_electric_guitar": "guitar",
    "acoustic_bass": "bass",
    "electric_bass": "bass",
}

MUSCRIPTOR_CONDITIONING_BY_FAMILY = {
    "piano": ["acoustic_piano", "electric_piano"],
    "guitar": [
        "acoustic_guitar",
        "clean_electric_guitar",
        "distorted_electric_guitar",
    ],
    "bass": ["acoustic_bass", "electric_bass"],
    "drums": ["drums"],
    "voice": ["voice"],
    "vocals": ["voice"],
}


@dataclass(frozen=True)
class MuScriptorCapability:
    available: bool
    reason: str | None = None


@dataclass
class MuScriptorResult:
    instruments: dict[str, dict[str, list[dict[str, Any]]]]
    beat_grid: dict[str, Any] | None
    progress: dict[str, int] | None = None


@dataclass
class PianoTranscriptionResult:
    notes: list[dict[str, Any]]
    pedal_events: list[dict[str, float]]
    diagnostics: dict[str, Any]


def _instrument_name(value: Any) -> str:
    normalized = re.sub(r"[^a-z0-9_]+", "_", str(value or "unknown").strip().lower())
    return normalized.strip("_")[:32] or "unknown"


def _drum_class(pitch: int) -> str:
    if pitch in {35, 36}:
        return "kick"
    if pitch in {37, 38, 39, 40}:
        return "snare"
    if pitch in {42, 44}:
        return "hihat_closed"
    if pitch == 46:
        return "hihat_open"
    if pitch in {41, 43, 45}:
        return "tom_low"
    if pitch in {47, 48}:
        return "tom_mid"
    if pitch in {50}:
        return "tom_high"
    if pitch in {49, 52, 55, 57}:
        return "crash"
    return "ride" if pitch in {51, 53, 59} else "snare"


@dataclass
class MuScriptorEventCollector:
    """Empareja los eventos start/end; aplica el retardo sólo al cerrar el stream."""

    starts: dict[int, dict[str, Any]] = field(default_factory=dict)
    notes: dict[str, list[dict[str, Any]]] = field(default_factory=lambda: defaultdict(list))
    hits: dict[str, list[dict[str, Any]]] = field(default_factory=lambda: defaultdict(list))
    beat_grid: dict[str, Any] | None = None
    progress: dict[str, int] | None = None
    completed: bool = False

    def feed(self, payload: dict[str, Any]) -> None:
        event_type = payload.get("type")
        if event_type == "start":
            self.starts[int(payload["index"])] = payload
            return
        if event_type == "end":
            start = self.starts.pop(int(payload["start_event_index"]), None)
            if start is None:
                return
            instrument = _instrument_name(start.get("instrument"))
            pitch = max(0, min(127, int(start["pitch"])))
            onset = float(start["start_time"])
            if instrument == "drums":
                self.hits[instrument].append(
                    {
                        "onset": onset,
                        "drum_class": _drum_class(pitch),
                        "velocity": 80,
                    }
                )
            else:
                offset = max(onset + 0.01, float(payload["end_time"]))
                self.notes[instrument].append(
                    {
                        "onset": onset,
                        "offset": offset,
                        "pitch_midi": pitch,
                        "velocity": 80,
                    }
                )
            return
        if event_type == "progress":
            self.progress = {
                "completed": int(payload.get("completed", 0)),
                "total": max(1, int(payload.get("total", 1))),
            }
            return
        if event_type == "transcription_complete":
            grid = payload.get("beat_grid")
            self.beat_grid = dict(grid) if isinstance(grid, dict) else None
            self.completed = True

    def result(self) -> MuScriptorResult:
        if not self.completed:
            raise RetryableError("MuScriptor closed the stream before transcription completed")
        delay = float((self.beat_grid or {}).get("onset_delay") or 0.0)
        outputs: dict[str, dict[str, list[dict[str, Any]]]] = {}
        for instrument in sorted(set(self.notes) | set(self.hits)):
            notes = []
            for note in self.notes[instrument]:
                adjusted = dict(note)
                duration = max(0.01, note["offset"] - note["onset"])
                adjusted["onset"] = max(0.0, note["onset"] - delay)
                adjusted["offset"] = adjusted["onset"] + duration
                notes.append(adjusted)
            hits = [
                {**hit, "onset": max(0.0, hit["onset"] - delay)} for hit in self.hits[instrument]
            ]
            outputs[instrument] = {"notes": notes, "hits": hits}
        return MuScriptorResult(outputs, self.beat_grid, self.progress)


def collect_muscriptor_events(payloads: Iterable[dict[str, Any]]) -> MuScriptorResult:
    collector = MuScriptorEventCollector()
    for payload in payloads:
        collector.feed(payload)
    return collector.result()


def instrument_family(instrument: str) -> str:
    """Devuelve la familia estable usada para agrupar variantes de un instrumento."""

    return _INSTRUMENT_FAMILIES.get(instrument, instrument)


def _note_time(note: dict[str, Any]) -> float:
    return float(note.get("onset", 0.0))


def _substantial_start(notes: list[dict[str, Any]]) -> float:
    """Primer bloque realmente activo; ignora una etiqueta espuria aislada al comienzo."""

    if not notes:
        return float("inf")
    threshold = max(4, min(12, round(len(notes) * 0.02)))
    bins: dict[int, int] = defaultdict(int)
    for note in notes:
        bins[int(max(0.0, _note_time(note)) // 5.0)] += 1
    active = [index for index, count in bins.items() if count >= threshold]
    return 5.0 * min(active) if active else min(_note_time(note) for note in notes)


def _merge_instrument_variants(result: MuScriptorResult) -> list[dict[str, Any]]:
    """Conserva una identidad/timbre estable para variantes de una misma familia."""

    diagnostics: list[dict[str, Any]] = []
    by_family: dict[str, list[str]] = defaultdict(list)
    for instrument in result.instruments:
        by_family[instrument_family(instrument)].append(instrument)

    for family, variants in by_family.items():
        if family not in {"piano", "guitar", "bass"} or len(variants) < 2:
            continue
        stable = min(
            variants,
            key=lambda name: (
                _substantial_start(result.instruments[name].get("notes", [])),
                -len(result.instruments[name].get("notes", [])),
                name,
            ),
        )
        merged_notes: list[dict[str, Any]] = []
        merged_hits: list[dict[str, Any]] = []
        counts: dict[str, int] = {}
        for variant in variants:
            events = result.instruments[variant]
            notes = events.get("notes", [])
            counts[variant] = len(notes)
            merged_notes.extend(notes)
            merged_hits.extend(events.get("hits", []))
        merged_notes.sort(key=lambda note: (_note_time(note), int(note.get("pitch_midi", 0))))
        merged_hits.sort(key=lambda hit: float(hit.get("onset", 0.0)))
        result.instruments[stable] = {"notes": merged_notes, "hits": merged_hits}
        for variant in variants:
            if variant != stable:
                del result.instruments[variant]
        diagnostics.append(
            {
                "family": family,
                "stable_instrument": stable,
                "merged_instruments": sorted(variant for variant in variants if variant != stable),
                "note_counts": counts,
            }
        )
    return diagnostics


def _notes_between(notes: list[dict[str, Any]], start: float, end: float) -> list[dict[str, Any]]:
    return [note for note in notes if start <= _note_time(note) < end]


def _onset_groups(
    notes: list[dict[str, Any]], tolerance: float = 0.06
) -> list[list[dict[str, Any]]]:
    if not notes:
        return []
    ordered = sorted(notes, key=lambda note: (_note_time(note), int(note.get("pitch_midi", 0))))
    groups: list[list[dict[str, Any]]] = [[ordered[0]]]
    for note in ordered[1:]:
        if _note_time(note) - _note_time(groups[-1][0]) <= tolerance:
            groups[-1].append(note)
        else:
            groups.append([note])
    return groups


def _texture(notes: list[dict[str, Any]], window_seconds: float) -> dict[str, Any] | None:
    if not notes or window_seconds <= 0:
        return None
    pitches = np.asarray([float(note.get("pitch_midi", 0)) for note in notes])
    durations = np.asarray(
        [max(0.01, float(note.get("offset", 0.0)) - _note_time(note)) for note in notes]
    )
    pitch_classes = np.bincount(pitches.astype(int) % 12, minlength=12).astype(float)
    groups = _onset_groups(notes)
    polyphonic_notes = sum(len(group) for group in groups if len(group) >= 2)
    return {
        "density": len(notes) / window_seconds,
        "pitch_median": float(np.median(pitches)),
        "pitch_std": float(np.std(pitches)),
        "duration_median": float(np.median(durations)),
        "polyphonic_fraction": polyphonic_notes / len(notes),
        "pitch_classes": pitch_classes,
    }


def _cosine_similarity(left: np.ndarray, right: np.ndarray) -> float:
    denominator = float(np.linalg.norm(left) * np.linalg.norm(right))
    return float(np.dot(left, right) / denominator) if denominator > 0 else 0.0


def _continuation_note_ids(
    donor_notes: list[dict[str, Any]], candidate_notes: list[dict[str, Any]]
) -> set[int]:
    """Selecciona la voz polifónica sin absorber una guitarra simultánea aislada."""

    donor_groups = [group for group in _onset_groups(donor_notes) if len(group) >= 2]
    if not donor_groups:
        return set()
    expected_size = max(2, round(float(np.median([len(group) for group in donor_groups]))))
    donor_pitches = np.asarray(
        [float(note.get("pitch_midi", 0)) for note in donor_notes], dtype=float
    )
    pitch_center = float(np.median(donor_pitches))
    pitch_span = max(3.0, float(np.std(donor_pitches)))
    pitch_classes = np.bincount(donor_pitches.astype(int) % 12, minlength=12).astype(float)
    pitch_classes = (pitch_classes + 1.0) / (float(np.max(pitch_classes)) + 1.0)

    selected: set[int] = set()
    for group in _onset_groups(candidate_notes):
        if len(group) < 2:
            continue
        ranked = sorted(
            group,
            key=lambda note: (
                pitch_classes[int(note.get("pitch_midi", 0)) % 12]
                - abs(float(note.get("pitch_midi", 0)) - pitch_center) / (4.0 * pitch_span)
            ),
            reverse=True,
        )
        selected.update(id(note) for note in ranked[:expected_size])
    return selected


def _repair_piano_to_guitar_handoff(
    result: MuScriptorResult, duration_s: float
) -> list[dict[str, Any]]:
    """Recupera acordes de piano que MuScriptor reetiqueta como guitarra a mitad del tema.

    Es deliberadamente conservador: exige un piano denso que cese, un salto brusco de densidad
    en guitarra y una textura casi idéntica. Sólo mueve ataques polifónicos; las notas aisladas
    de la guitarra real permanecen en su pista.
    """

    repairs: list[dict[str, Any]] = []
    pianos = [name for name in result.instruments if instrument_family(name) == "piano"]
    guitars = [name for name in result.instruments if instrument_family(name) == "guitar"]
    for piano in pianos:
        piano_notes = result.instruments[piano].get("notes", [])
        if len(piano_notes) < 120:
            continue
        last_piano = max(_note_time(note) for note in piano_notes)
        if last_piano < 30.0 or duration_s - last_piano < 25.0:
            continue
        window = min(30.0, last_piano)
        piano_before = _notes_between(piano_notes, last_piano - window, last_piano + 0.001)
        piano_texture = _texture(piano_before, window)
        if piano_texture is None or piano_texture["density"] < 3.0:
            continue

        for guitar in guitars:
            guitar_notes = result.instruments[guitar].get("notes", [])
            guitar_before = _notes_between(guitar_notes, last_piano - window, last_piano)
            guitar_after = _notes_between(
                guitar_notes, last_piano + 0.1, min(duration_s, last_piano + window)
            )
            before_texture = _texture(guitar_before, window)
            after_window = max(0.1, min(window, duration_s - last_piano))
            after_texture = _texture(guitar_after, after_window)
            if after_texture is None:
                continue
            before_density = before_texture["density"] if before_texture else 0.0
            density_jump = after_texture["density"] / max(0.2, before_density)
            pitch_similarity = _cosine_similarity(
                piano_texture["pitch_classes"], after_texture["pitch_classes"]
            )
            duration_ratio = after_texture["duration_median"] / max(
                0.01, piano_texture["duration_median"]
            )
            compatible = (
                before_density <= piano_texture["density"] * 0.25
                and after_texture["density"] >= piano_texture["density"] * 0.25
                and density_jump >= 3.0
                and abs(after_texture["pitch_median"] - piano_texture["pitch_median"]) <= 5.0
                and abs(after_texture["pitch_std"] - piano_texture["pitch_std"]) <= 3.0
                and 0.5 <= duration_ratio <= 2.0
                and piano_texture["polyphonic_fraction"] >= 0.65
                and abs(after_texture["polyphonic_fraction"] - piano_texture["polyphonic_fraction"])
                <= 0.2
                and pitch_similarity >= 0.85
            )
            if not compatible:
                continue

            guitar_continuation = _notes_between(guitar_notes, last_piano + 0.1, duration_s + 0.001)
            moved_ids = _continuation_note_ids(piano_before, guitar_continuation)
            if len(moved_ids) < 30:
                continue
            moved = [note for note in guitar_notes if id(note) in moved_ids]
            retained = [note for note in guitar_notes if id(note) not in moved_ids]
            piano_notes.extend(moved)
            piano_notes.sort(key=lambda note: (_note_time(note), int(note.get("pitch_midi", 0))))
            result.instruments[guitar]["notes"] = retained
            repairs.append(
                {
                    "from_instrument": guitar,
                    "to_instrument": piano,
                    "boundary_seconds": round(last_piano, 3),
                    "moved_notes": len(moved),
                    "retained_guitar_notes": len(retained),
                    "pitch_class_similarity": round(pitch_similarity, 3),
                    "density_jump": round(density_jump, 2),
                }
            )
            break
    return repairs


def stabilize_instrument_identities(result: MuScriptorResult, duration_s: float) -> dict[str, Any]:
    """Estabiliza identidad y timbre de las pistas sin fusionar instrumentos simultáneos."""

    family_merges = _merge_instrument_variants(result)
    handoff_repairs = _repair_piano_to_guitar_handoff(result, duration_s)
    return {
        "method": MUSCRIPTOR_IDENTITY_VERSION,
        "family_merges": family_merges,
        "handoff_repairs": handoff_repairs,
    }


def _fit_events_to_audio_duration(result: MuScriptorResult, duration_s: float) -> None:
    """Descarta el relleno final del modelo y recorta eventos al audio real."""

    for instrument, events in list(result.instruments.items()):
        notes: list[dict[str, Any]] = []
        for note in events.get("notes", []):
            onset = float(note.get("onset", 0.0))
            offset = float(note.get("offset", onset + 0.01))
            if not np.isfinite(onset) or onset >= duration_s:
                continue
            onset = max(0.0, onset)
            if not np.isfinite(offset):
                offset = onset + 0.01
            offset = min(duration_s, max(onset + 0.01, offset))
            if offset <= onset:
                continue
            note["onset"] = onset
            note["offset"] = offset
            notes.append(note)

        hits: list[dict[str, Any]] = []
        for hit in events.get("hits", []):
            onset = float(hit.get("onset", 0.0))
            if not np.isfinite(onset) or onset >= duration_s:
                continue
            hit["onset"] = max(0.0, onset)
            hits.append(hit)

        if notes or hits:
            result.instruments[instrument] = {"notes": notes, "hits": hits}
        else:
            del result.instruments[instrument]


def apply_audio_velocities(audio_path: Path, result: MuScriptorResult) -> dict[str, Any]:
    """Estima la dinámica MIDI con la energía local de la mezcla en cada ataque.

    MuScriptor 0.3 devuelve ataques y finales, pero no velocidades. La ventana corta evita
    que el nivel sostenido domine la articulación y la normalización robusta conserva el
    contraste musical aunque la mezcla completa esté masterizada a un nivel alto.
    """

    samples, sample_rate = sf.read(audio_path, dtype="float32", always_2d=True)
    if samples.size == 0 or sample_rate <= 0:
        return {"method": "mix_onset_rms", "events": 0}

    power = np.mean(np.square(samples, dtype=np.float64), axis=1)
    _fit_events_to_audio_duration(result, len(power) / sample_rate)
    prefix = np.concatenate(([0.0], np.cumsum(power, dtype=np.float64)))
    measured: list[tuple[dict[str, Any], float]] = []

    for events in result.instruments.values():
        for event in [*events.get("notes", []), *events.get("hits", [])]:
            onset = max(0.0, float(event.get("onset", 0.0)))
            start = min(len(power) - 1, max(0, int((onset - 0.015) * sample_rate)))
            stop = min(len(power), max(start + 1, int((onset + 0.12) * sample_rate)))
            mean_power = (prefix[stop] - prefix[start]) / max(1, stop - start)
            measured.append((event, 10.0 * np.log10(max(mean_power, 1e-12))))

    if not measured:
        return {"method": "mix_onset_rms", "events": 0}

    levels = np.asarray([level for _, level in measured], dtype=np.float64)
    low, center, high = np.percentile(levels, [10, 50, 90])
    lower_span = max(3.0, center - low)
    upper_span = max(3.0, high - center)
    velocities: list[int] = []
    for event, level in measured:
        if level < center:
            normalized = (level - center) / lower_span
        else:
            normalized = (level - center) / upper_span
        velocity = int(round(82 + 34 * float(np.clip(normalized, -1.0, 1.0))))
        event["velocity"] = velocity
        velocities.append(velocity)

    return {
        "method": "mix_onset_rms",
        "events": len(velocities),
        "min": min(velocities),
        "max": max(velocities),
        "median": int(round(float(np.median(velocities)))),
    }


async def probe_muscriptor(base_url: str, *, timeout_seconds: float = 2.0) -> MuScriptorCapability:
    try:
        async with httpx.AsyncClient(timeout=timeout_seconds) as client:
            response = await client.get(f"{base_url.rstrip('/')}/health")
        if response.status_code == 200 and response.json().get("status") == "ok":
            return MuScriptorCapability(True)
        return MuScriptorCapability(False, f"HTTP health check returned {response.status_code}")
    except (httpx.HTTPError, ValueError) as exc:
        return MuScriptorCapability(False, f"local service is not accessible: {exc}")


async def transcribe_with_muscriptor(
    audio_path: Path,
    *,
    base_url: str,
    timeout_seconds: float,
    client_id: str,
    auth_token: str | None = None,
    source_url: str | None = None,
    instruments: list[str] | None = None,
    on_progress: Callable[[int, int], Awaitable[None]] | None = None,
) -> MuScriptorResult:
    collector = MuScriptorEventCollector()
    timeout = httpx.Timeout(timeout_seconds, connect=5.0, write=60.0, pool=5.0)
    form: dict[str, Any] = {
        "detect_tempo": "best-effort",
        "instruments": instruments or [],
    }
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            audio = None
            try:
                request_kwargs: dict[str, Any]
                if source_url:
                    request_kwargs = {
                        "json": {
                            "source_url": source_url,
                            "detect_tempo": form["detect_tempo"],
                            "instruments": form["instruments"],
                        }
                    }
                else:
                    audio = audio_path.open("rb")
                    request_kwargs = {
                        "data": form,
                        "files": {"file": (audio_path.name, audio, "audio/wav")},
                    }
                async with client.stream(
                    "POST",
                    f"{base_url.rstrip('/')}/transcribe",
                    headers={
                        "X-Client-Id": client_id,
                        **(
                            {"Authorization": f"Bearer {auth_token}"}
                            if auth_token
                            else {}
                        ),
                    },
                    **request_kwargs,
                ) as response:
                    if response.status_code == 503:
                        raise RetryableError("MuScriptor is busy with another transcription")
                    if response.status_code >= 500:
                        raise RetryableError(f"MuScriptor returned HTTP {response.status_code}")
                    if response.status_code >= 400:
                        body = (await response.aread()).decode(errors="replace")[:500]
                        raise InvalidInputError(
                            f"MuScriptor rejected the audio (HTTP {response.status_code}): {body}"
                        )
                    async for line in response.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        try:
                            payload = json.loads(line.removeprefix("data:").strip())
                        except (TypeError, ValueError, json.JSONDecodeError):
                            continue
                        if not isinstance(payload, dict):
                            continue
                        collector.feed(payload)
                        if payload.get("type") == "progress" and on_progress is not None:
                            await on_progress(
                                int(payload.get("completed", 0)),
                                max(1, int(payload.get("total", 1))),
                            )
            finally:
                if audio is not None:
                    audio.close()
    except (httpx.TimeoutException, httpx.NetworkError) as exc:
        raise RetryableError(f"Could not communicate with MuScriptor: {exc}") from exc
    return collector.result()


async def transcribe_piano_stem(
    audio_path: Path,
    *,
    base_url: str,
    timeout_seconds: float,
    client_id: str,
    auth_token: str | None = None,
    source_url: str | None = None,
) -> PianoTranscriptionResult:
    """Transcribe un stem de piano con el CRNN especializado de alta resolución."""

    timeout = httpx.Timeout(timeout_seconds, connect=5.0, write=60.0, pool=5.0)
    headers = {
        "X-Client-Id": client_id,
        **({"Authorization": f"Bearer {auth_token}"} if auth_token else {}),
    }
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            if source_url:
                response = await client.post(
                    f"{base_url.rstrip('/')}/transcribe/piano",
                    headers=headers,
                    json={"source_url": source_url},
                )
            else:
                with audio_path.open("rb") as audio:
                    response = await client.post(
                        f"{base_url.rstrip('/')}/transcribe/piano",
                        headers=headers,
                        files={"file": (audio_path.name, audio, "audio/wav")},
                    )
        if response.status_code == 503:
            raise RetryableError("The piano transcription service is busy")
        if response.status_code >= 500:
            raise RetryableError(
                f"The piano transcription service returned HTTP {response.status_code}"
            )
        if response.status_code >= 400:
            raise InvalidInputError(
                "The piano transcription service rejected the audio "
                f"(HTTP {response.status_code}): {response.text[:500]}"
            )
        try:
            payload = response.json()
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise RetryableError("The piano transcription service returned invalid JSON") from exc
    except (httpx.TimeoutException, httpx.NetworkError) as exc:
        raise RetryableError(
            f"Could not communicate with the piano transcription service: {exc}"
        ) from exc

    notes = payload.get("notes") if isinstance(payload, dict) else None
    pedal_events = payload.get("pedal_events") if isinstance(payload, dict) else None
    diagnostics = payload.get("diagnostics") if isinstance(payload, dict) else None
    if not isinstance(notes, list) or not isinstance(pedal_events, list):
        raise RetryableError("The piano transcription service returned an incomplete result")
    return PianoTranscriptionResult(
        notes=notes,
        pedal_events=pedal_events,
        diagnostics=diagnostics if isinstance(diagnostics, dict) else {},
    )
