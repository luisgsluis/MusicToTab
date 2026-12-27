"use client";

import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { apiFetch } from "../lib/api";
import { useModalFocusTrap } from "../lib/modal-focus";

export interface AudioMixerTrack {
  id: string;
  label: string;
  url: string;
  color: string;
  kind: "mix" | "stem";
  stemName?: string;
  defaultSelected?: boolean;
  mp3ExportUrl?: string;
  canSplitGuitars?: boolean;
}

export type TrackTranscriptionBackend = "muscriptor" | "high_resolution_piano";

interface Mp3ExportResponse {
  download_url: string | null;
}

interface Props {
  tracks: AudioMixerTrack[];
  mixExportUrl?: string;
  transcriptionSourceId?: string | null;
  transcriptionDisabled?: boolean;
  onSelectTranscription?: (
    track: AudioMixerTrack,
    backend: TrackTranscriptionBackend,
  ) => void;
  onSplitGuitars?: (track: AudioMixerTrack) => void;
}

interface AudioGraphTrack {
  source: MediaElementAudioSourceNode;
  gain: GainNode;
}

type SignalsmithStretchNode = import("signalsmith-stretch").SignalsmithStretchNode;

const SPECTRUM_BANDS = 64;
const SPECTRUM_MIN_HZ = 40;
const SPECTRUM_MAX_HZ = 16_000;
const PITCH_TONALITY_LIMIT_HZ = 8_000;

function formatTime(seconds: number): string {
  if (!Number.isFinite(seconds)) return "0:00.0";
  const safe = Math.max(0, seconds);
  const minutes = Math.floor(safe / 60);
  return `${minutes}:${(safe % 60).toFixed(1).padStart(4, "0")}`;
}

function seedFor(value: string): number {
  return [...value].reduce((seed, character) => (seed * 31 + character.charCodeAt(0)) % 997, 17);
}

function TrackWaveform({
  track,
  position,
  duration,
  onSeek,
}: {
  track: AudioMixerTrack;
  position: number;
  duration: number;
  onSeek: (value: number) => void;
}) {
  const seed = seedFor(track.id);
  return (
    <div className="mini-waveform">
      <span aria-hidden="true">
        {Array.from({ length: 52 }, (_, index) => (
          <i
            key={index}
            style={{
              height: `${18 + ((seed * (index + 5) + index * index * 13) % 76)}%`,
              background: track.color,
            }}
          />
        ))}
        <b style={{ left: `${duration > 0 ? (position / duration) * 100 : 0}%` }} />
      </span>
      <input
        type="range"
        min={0}
        max={Math.max(0.01, duration)}
        step={0.02}
        value={Math.min(position, duration)}
        aria-label={`${track.label} position`}
        onChange={(event) => onSeek(Number(event.target.value))}
      />
    </div>
  );
}

export default function AudioStemMixer({
  tracks,
  mixExportUrl,
  transcriptionSourceId = null,
  transcriptionDisabled = false,
  onSelectTranscription,
  onSplitGuitars,
}: Props) {
  const audioRefs = useRef(new Map<string, HTMLAudioElement>());
  const audioContextRef = useRef<AudioContext | null>(null);
  const analyserRef = useRef<AnalyserNode | null>(null);
  const mixBusRef = useRef<GainNode | null>(null);
  const pitchNodeRef = useRef<SignalsmithStretchNode | null>(null);
  const pitchLatencyRef = useRef(0);
  const pitchSemitonesRef = useRef(0);
  const audioGraphRef = useRef(new Map<string, AudioGraphTrack>());
  const frequencyDataRef = useRef<Float32Array<ArrayBuffer> | null>(null);
  const spectrumCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const animationRef = useRef<number | null>(null);
  const lastUiUpdateRef = useRef(0);
  const positionRef = useRef(0);
  const selectedRef = useRef(new Set(tracks.filter((track) => track.defaultSelected).map((track) => track.id)));
  const effectiveIdsRef = useRef(new Set(selectedRef.current));
  /** Los que suenan de verdad: el original o las pistas, nunca los dos. */
  const playableRef = useRef<HTMLAudioElement[]>([]);
  const stemsBeforeMixRef = useRef<Set<string> | null>(null);
  const volumesRef = useRef<Record<string, number>>({});
  const [selected, setSelected] = useState<Set<string>>(new Set(selectedRef.current));
  const [muted, setMuted] = useState<Set<string>>(new Set());
  const [solo, setSolo] = useState<Set<string>>(new Set());
  const [volumes, setVolumes] = useState<Record<string, number>>({});
  const [playing, setPlaying] = useState(false);
  const [position, setPosition] = useState(0);
  const [duration, setDuration] = useState(0);
  const [pitchSemitones, setPitchSemitones] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [exporting, setExporting] = useState<string | null>(null);
  const [exportingMix, setExportingMix] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [spectrumExpanded, setSpectrumExpanded] = useState(false);
  const [openTrackMenu, setOpenTrackMenu] = useState<string | null>(null);
  const [pianoBackends, setPianoBackends] = useState<
    Record<string, TrackTranscriptionBackend>
  >({});
  const trackSheetRef = useModalFocusTrap<HTMLElement>(openTrackMenu !== null, () => setOpenTrackMenu(null));

  const signature = tracks.map((track) => track.id).join("|");

  function transcriptionBackendFor(track: AudioMixerTrack): TrackTranscriptionBackend {
    return track.stemName === "piano"
      ? pianoBackends[track.id] ?? "muscriptor"
      : "muscriptor";
  }

  function togglePianoBackend(track: AudioMixerTrack) {
    setPianoBackends((current) => ({
      ...current,
      [track.id]:
        (current[track.id] ?? "muscriptor") === "muscriptor"
          ? "high_resolution_piano"
          : "muscriptor",
    }));
  }

  useEffect(() => {
    const valid = new Set(tracks.map((track) => track.id));
    const next = new Set([...selectedRef.current].filter((id) => valid.has(id)));
    if (next.size === 0) {
      tracks.filter((track) => track.defaultSelected).forEach((track) => next.add(track.id));
    }
    selectedRef.current = next;
    setSelected(new Set(next));
  }, [signature, tracks]);

  const effectiveIds = useMemo(() => {
    const soloed = solo.size > 0;
    return [...selected].filter((id) => !muted.has(id) && (!soloed || solo.has(id)));
  }, [muted, selected, solo]);

  const mixSelected = tracks.some((track) => track.kind === "mix" && selected.has(track.id));

  const paintSpectrum = useCallback((active: boolean) => {
    const canvas = spectrumCanvasRef.current;
    if (!canvas) return;
    const width = canvas.clientWidth;
    const height = canvas.clientHeight;
    if (width <= 0 || height <= 0) return;

    const pixelRatio = Math.min(2, window.devicePixelRatio || 1);
    const targetWidth = Math.round(width * pixelRatio);
    const targetHeight = Math.round(height * pixelRatio);
    if (canvas.width !== targetWidth || canvas.height !== targetHeight) {
      canvas.width = targetWidth;
      canvas.height = targetHeight;
    }
    const drawing = canvas.getContext("2d");
    if (!drawing) return;
    drawing.setTransform(pixelRatio, 0, 0, pixelRatio, 0, 0);
    drawing.clearRect(0, 0, width, height);

    const analyser = analyserRef.current;
    if (!active || !analyser) return;
    let frequencyData = frequencyDataRef.current;
    if (!frequencyData || frequencyData.length !== analyser.frequencyBinCount) {
      frequencyData = new Float32Array(
        new ArrayBuffer(analyser.frequencyBinCount * Float32Array.BYTES_PER_ELEMENT),
      );
      frequencyDataRef.current = frequencyData;
    }
    analyser.getFloatFrequencyData(frequencyData);

    const sampleRate = audioContextRef.current?.sampleRate ?? 44_100;
    const binWidth = sampleRate / analyser.fftSize;
    const frequencyRatio = SPECTRUM_MAX_HZ / SPECTRUM_MIN_HZ;
    const bandSlot = width / SPECTRUM_BANDS;
    const barGap = Math.min(4, Math.max(1.5, bandSlot * 0.18));
    const barWidth = Math.max(1, bandSlot - barGap);
    drawing.shadowBlur = 5;

    for (let band = 0; band < SPECTRUM_BANDS; band += 1) {
      const lowHz = SPECTRUM_MIN_HZ * frequencyRatio ** (band / SPECTRUM_BANDS);
      const highHz = SPECTRUM_MIN_HZ * frequencyRatio ** ((band + 1) / SPECTRUM_BANDS);
      const firstBin = Math.max(1, Math.floor(lowHz / binWidth));
      const lastBin = Math.min(frequencyData.length - 1, Math.max(firstBin, Math.ceil(highHz / binWidth)));
      let power = 0;
      let samples = 0;
      for (let bin = firstBin; bin <= lastBin; bin += 1) {
        const decibels = frequencyData[bin];
        if (Number.isFinite(decibels)) {
          power += 10 ** (decibels / 10);
          samples += 1;
        }
      }
      const bandDb = samples > 0 && power > 0 ? 10 * Math.log10(power / samples) : analyser.minDecibels;
      const level = Math.max(0, Math.min(1, (bandDb - analyser.minDecibels) / (analyser.maxDecibels - analyser.minDecibels)));
      if (level <= 0.002) continue;
      const barHeight = Math.max(1, level * height);
      // El tono recorre el espectro cromático de forma continua según la frecuencia. El nivel
      // modifica saturación y luminosidad: una misma banda conserva su familia de color, pero se
      // vuelve más viva y luminosa cuando aumenta su energía.
      const frequencyPosition = band / (SPECTRUM_BANDS - 1);
      const hue = 195 - frequencyPosition * 205;
      const saturation = 68 + level * 28;
      const lightness = 22 + level * 46;
      drawing.fillStyle = `hsl(${hue} ${saturation}% ${lightness}%)`;
      drawing.shadowColor = `hsl(${hue} ${Math.min(100, saturation + 4)}% ${Math.min(78, lightness + 8)}% / ${0.12 + level * 0.28})`;
      drawing.fillRect(band * bandSlot + barGap / 2, height - barHeight, barWidth, barHeight);
    }
  }, []);

  const syncAudioGraph = useCallback(() => {
    const context = audioContextRef.current;
    if (!context) return;
    for (const [id, graph] of audioGraphRef.current) {
      const target = effectiveIdsRef.current.has(id) ? (volumesRef.current[id] ?? 0.86) : 0;
      graph.gain.gain.setTargetAtTime(target, context.currentTime, 0.012);
    }
  }, []);

  /** Sin cambio de tono la mezcla va directa: el transpositor colorea el sonido y gasta CPU. */
  const routePitch = useCallback(async () => {
    const context = audioContextRef.current;
    const mixBus = mixBusRef.current;
    const analyser = analyserRef.current;
    if (!context || !mixBus || !analyser) return;
    if (pitchSemitonesRef.current !== 0 && !pitchNodeRef.current) {
      if (!context.audioWorklet) {
        throw new Error("This browser cannot shift audio pitch in real time.");
      }
      const { default: createSignalsmithStretch } = await import("signalsmith-stretch");
      const created = await createSignalsmithStretch(context, {
        numberOfInputs: 1,
        numberOfOutputs: 1,
        outputChannelCount: [2],
        channelCount: 2,
        channelCountMode: "explicit",
      });
      await created.configure({ preset: "default", splitComputation: true });
      pitchLatencyRef.current = await created.latency();
      // Mientras se preparaba, el reproductor pudo cerrarse u otra llamada adelantarse.
      if (audioContextRef.current !== context) return;
      if (!pitchNodeRef.current) {
        pitchNodeRef.current = created;
        created.connect(analyser);
      }
    }
    const semitones = pitchSemitonesRef.current;
    const pitchNode = pitchNodeRef.current;
    if (pitchNode) {
      await pitchNode.schedule({
        active: semitones !== 0,
        output: context.currentTime + (semitones !== 0 ? pitchLatencyRef.current : 0),
        rate: 1,
        semitones,
        tonalityHz: PITCH_TONALITY_LIMIT_HZ,
        formantSemitones: 0,
        formantCompensation: true,
        formantBaseHz: 0,
      });
      if (audioContextRef.current !== context) return;
    }
    mixBus.disconnect();
    mixBus.connect(pitchNode && semitones !== 0 ? pitchNode : analyser);
  }, []);

  const ensureAudioGraph = useCallback(async () => {
    let context = audioContextRef.current;
    if (!context) {
      context = new AudioContext();
      const analyser = context.createAnalyser();
      analyser.fftSize = 4096;
      analyser.minDecibels = -95;
      analyser.maxDecibels = -12;
      analyser.smoothingTimeConstant = 0.42;
      audioContextRef.current = context;
      analyserRef.current = analyser;
    }
    const analyser = analyserRef.current;
    if (!analyser) return;

    let mixBus = mixBusRef.current;
    if (!mixBus) {
      mixBus = context.createGain();
      mixBusRef.current = mixBus;
      analyser.connect(context.destination);
    }

    for (const [id, audio] of audioRefs.current) {
      if (audioGraphRef.current.has(id)) continue;
      const source = context.createMediaElementSource(audio);
      const gain = context.createGain();
      source.connect(gain);
      gain.connect(mixBus);
      audioGraphRef.current.set(id, { source, gain });
    }
    syncAudioGraph();
    if (context.state === "suspended") await context.resume();
    await routePitch();
  }, [routePitch, syncAudioGraph]);

  useEffect(() => {
    effectiveIdsRef.current = new Set(effectiveIds);
    volumesRef.current = volumes;
    syncAudioGraph();
  }, [effectiveIds, syncAudioGraph, volumes]);

  const stopAnimation = useCallback(() => {
    if (animationRef.current !== null) {
      window.cancelAnimationFrame(animationRef.current);
      animationRef.current = null;
    }
  }, []);

  const haltAudioElements = useCallback(() => {
    for (const audio of audioRefs.current.values()) audio.pause();
  }, []);

  const animate = useCallback(() => {
    const master = playableRef.current[0];
    if (effectiveIdsRef.current.size === 0 || !master) {
      haltAudioElements();
      setPlaying(false);
      paintSpectrum(false);
      animationRef.current = null;
      return;
    }
    const current = master.currentTime;
    positionRef.current = current;
    if (performance.now() - lastUiUpdateRef.current > 45) {
      setPosition(current);
      lastUiUpdateRef.current = performance.now();
    }
    for (const audio of playableRef.current) {
      if (audio !== master && Math.abs(audio.currentTime - current) > 0.05) {
        audio.currentTime = Math.min(
          current,
          Number.isFinite(audio.duration) ? Math.max(0, audio.duration - 0.01) : current,
        );
      }
    }
    paintSpectrum(true);
    if (master.ended || (duration > 0 && current >= duration - 0.03)) {
      haltAudioElements();
      setPlaying(false);
      paintSpectrum(false);
      animationRef.current = null;
      return;
    }
    animationRef.current = window.requestAnimationFrame(animate);
  }, [duration, haltAudioElements, paintSpectrum]);

  const pause = useCallback(() => {
    haltAudioElements();
    stopAnimation();
    paintSpectrum(false);
    setPlaying(false);
  }, [haltAudioElements, paintSpectrum, stopAnimation]);

  useEffect(() => {
    paintSpectrum(false);
    const audioGraph = audioGraphRef.current;
    return () => {
      pause();
      for (const graph of audioGraph.values()) {
        graph.source.disconnect();
        graph.gain.disconnect();
      }
      audioGraph.clear();
      pitchNodeRef.current?.disconnect();
      mixBusRef.current?.disconnect();
      analyserRef.current?.disconnect();
      const context = audioContextRef.current;
      audioContextRef.current = null;
      analyserRef.current = null;
      mixBusRef.current = null;
      pitchNodeRef.current = null;
      pitchLatencyRef.current = 0;
      if (context && context.state !== "closed") void context.close();
    };
  }, [paintSpectrum, pause]);

  async function play() {
    setError(null);
    if (effectiveIds.length === 0) {
      setError("Select at least one audible track.");
      return;
    }
    stopAnimation();
    effectiveIdsRef.current = new Set(effectiveIds);
    volumesRef.current = volumes;
    try {
      await ensureAudioGraph();
      // Keep every stem on the same clock. Selection, mute and solo are applied at
      // the GainNode, because pausing one track makes it rejoin the mix late.
      haltAudioElements();
      const playable = tracks
        .filter((track) => (track.kind === "mix") === mixSelected)
        .flatMap((track) => audioRefs.current.get(track.id) ?? []);
      playableRef.current = playable;
      for (const audio of playable) {
        const lastPlayablePosition = Number.isFinite(audio.duration)
          ? Math.max(0, audio.duration - 0.01)
          : positionRef.current;
        audio.currentTime = Math.min(positionRef.current, lastPlayablePosition);
      }
      await Promise.all(playable.map((audio) => audio.play()));
      setPlaying(true);
      animationRef.current = window.requestAnimationFrame(animate);
    } catch (caught) {
      pause();
      setError(caught instanceof Error ? caught.message : "Could not start audio playback");
    }
  }

  function stop() {
    pause();
    positionRef.current = 0;
    setPosition(0);
    for (const audio of audioRefs.current.values()) audio.currentTime = 0;
  }

  function seek(next: number) {
    const target = Math.max(0, Math.min(duration, next));
    positionRef.current = target;
    setPosition(target);
    for (const audio of audioRefs.current.values()) {
      if (Number.isFinite(audio.duration)) audio.currentTime = Math.min(target, Math.max(0, audio.duration - 0.01));
    }
  }

  function changePitch(next: number) {
    const semitones = Math.max(-6, Math.min(6, Math.round(next)));
    pitchSemitonesRef.current = semitones;
    setPitchSemitones(semitones);
    void routePitch().catch(() => setError("Could not apply the requested pitch shift."));
  }

  // Pasar del original a las pistas, o al revés, con la canción sonando: sigue donde iba.
  const playRef = useRef(play);
  useEffect(() => {
    playRef.current = play;
  });
  const playingGroupRef = useRef(mixSelected);
  useEffect(() => {
    if (playingGroupRef.current === mixSelected) return;
    playingGroupRef.current = mixSelected;
    if (playableRef.current.some((audio) => !audio.paused)) void playRef.current();
  }, [mixSelected]);

  function toggleSelected(id: string) {
    const kindOf = new Map(tracks.map((track) => [track.id, track.kind]));
    const isMix = kindOf.get(id) === "mix";
    let next = new Set(selectedRef.current);
    if (next.has(id)) {
      next.delete(id);
      // Al quitar el original vuelven las pistas que había.
      if (isMix && stemsBeforeMixRef.current) next = new Set(stemsBeforeMixRef.current);
    } else if (isMix) {
      // El original ya contiene todas las pistas: a la vez sonarían dobles y desfasadas.
      stemsBeforeMixRef.current = next.size > 0 ? next : null;
      next = new Set([id]);
    } else {
      next = new Set([...next].filter((other) => kindOf.get(other) !== "mix"));
      next.add(id);
    }
    selectedRef.current = next;
    setSelected(new Set(next));
    setSolo((current) => new Set([...current].filter((soloed) => next.has(soloed))));
  }

  function toggleSolo(id: string) {
    const enabling = !solo.has(id);
    if (enabling && !selectedRef.current.has(id)) toggleSelected(id);
    setSolo((current) => {
      const next = new Set(current);
      if (enabling) next.add(id);
      else next.delete(id);
      return next;
    });
  }

  function toggleSet(id: string, current: Set<string>, setter: (value: Set<string>) => void) {
    const next = new Set(current);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    setter(next);
  }

  const pitchSuffix =
    pitchSemitones === 0 ? "" : ` (${pitchSemitones > 0 ? "+" : ""}${pitchSemitones})`;

  async function exportMp3(track: AudioMixerTrack) {
    if (!track.mp3ExportUrl) return;
    setError(null);
    setExporting(track.id);
    try {
      const transposed = pitchSemitones !== 0 && mixExportUrl;
      const exported = await apiFetch<Mp3ExportResponse>(
        transposed ? mixExportUrl : track.mp3ExportUrl,
        {
          method: "POST",
          ...(transposed && {
            body: JSON.stringify({
              tracks: [{ audio_asset_id: track.id, volume: 1 }],
              semitones: pitchSemitones,
            }),
          }),
        },
        true,
      );
      if (!exported.download_url) throw new Error("The MP3 download is not available");
      const link = document.createElement("a");
      link.href = exported.download_url;
      link.download = `${track.label}${pitchSuffix}.mp3`;
      document.body.appendChild(link);
      link.click();
      link.remove();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Could not export the track to MP3");
    } finally {
      setExporting(null);
    }
  }

  async function exportSelectedMix() {
    if (!mixExportUrl) return;
    const audible = new Set(effectiveIds);
    const audibleTracks = tracks.filter((track) => audible.has(track.id));
    // El original suena solo: ya contiene todos los stems.
    const onlyOriginal = audibleTracks.length === 1 && audibleTracks[0].kind === "mix";
    const mixTracks = audibleTracks
      .filter((track) => onlyOriginal || track.kind === "stem")
      .map((track) => ({
        audio_asset_id: track.id,
        volume: volumes[track.id] ?? 0.86,
      }));
    if (mixTracks.length === 0) {
      setError("Select at least one audible track to export the mix.");
      return;
    }
    setError(null);
    setExportingMix(true);
    try {
      const exported = await apiFetch<Mp3ExportResponse>(
        mixExportUrl,
        {
          method: "POST",
          body: JSON.stringify({ tracks: mixTracks, semitones: pitchSemitones }),
        },
        true,
      );
      if (!exported.download_url) throw new Error("The mixed MP3 download is not available");
      const link = document.createElement("a");
      link.href = exported.download_url;
      link.download = `${onlyOriginal ? "original" : "selected-stems-mix"}${pitchSuffix}.mp3`;
      document.body.appendChild(link);
      link.click();
      link.remove();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Could not export the selected mix");
    } finally {
      setExportingMix(false);
    }
  }

  if (tracks.length === 0) {
    return <div className="studio-empty">There is no playable mix or stems yet.</div>;
  }

  return (
    <div className="audio-mixer">
      <header className="audio-mixer-header">
        <div className="transport-bar">
          <div className="transport-primary">
            <button className="transport-main" type="button" onClick={playing ? pause : play} aria-label={playing ? "Pause" : "Play"}>
              {playing ? <span className="transport-pause-bars" aria-hidden="true">❚❚</span> : <span className="transport-play-triangle" aria-hidden="true" />}
            </button>
            <button className="transport-icon" type="button" onClick={stop} aria-label="Stop and return to the beginning">■</button>
            <output className="transport-time">{formatTime(position)}</output>
            <input
              className="transport-seek"
              type="range"
              min={0}
              max={Math.max(0.01, duration)}
              step={0.02}
              value={Math.min(position, duration)}
              aria-label="Audio position"
              onChange={(event) => seek(Number(event.target.value))}
            />
            <span className="transport-duration">{formatTime(duration)}</span>
            <button
              type="button"
              className="audio-settings-toggle"
              aria-expanded={settingsOpen}
              aria-controls="audio-transport-settings"
              onClick={() => setSettingsOpen((open) => !open)}
            >
              Settings
            </button>
          </div>
          <div id="audio-transport-settings" className={`audio-transport-settings ${settingsOpen ? "is-open" : ""}`}>
            <label className="transport-tone audio-pitch-control" title="Shift pitch without changing speed while preserving formants">
              <span>PITCH</span>
              <input
                type="range"
                min={-6}
                max={6}
                step={1}
                value={pitchSemitones}
                aria-label="Audio pitch shift in semitones"
                onChange={(event) => changePitch(Number(event.target.value))}
              />
              <output>{pitchSemitones > 0 ? `+${pitchSemitones}` : pitchSemitones}</output>
            </label>
            <button type="button" onClick={() => changePitch(0)} disabled={pitchSemitones === 0}>Reset pitch</button>
            {mixExportUrl && (
              <button
                type="button"
                className="mixer-mix-export"
                disabled={exportingMix}
                onClick={() => void exportSelectedMix()}
                title="Download what you are hearing, with its volume levels and pitch"
              >
                {exportingMix ? "Preparing mix…" : `Download mix MP3${pitchSuffix}`}
              </button>
            )}
            <span className={`transport-led ${playing ? "is-on" : ""}`} aria-hidden="true" />
            <span className="transport-label">AUDIO ENGINE</span>
          </div>
        </div>

        <div className={`spectrum-panel ${spectrumExpanded ? "is-expanded" : ""}`} aria-label="Real-time spectrum analyzer from 40 Hz to 16 kHz">
          <canvas ref={spectrumCanvasRef} className="spectrum-canvas" aria-hidden="true" />
          <div className="spectrum-scale"><span>40 Hz</span><span>400 Hz</span><span>4 kHz</span><span>16 kHz</span></div>
          <button
            type="button"
            className="spectrum-expand"
            aria-pressed={spectrumExpanded}
            onClick={() => setSpectrumExpanded((expanded) => !expanded)}
          >
            {spectrumExpanded ? "Collapse analyzer" : "Expand analyzer"}
          </button>
        </div>
      </header>

      <div className="mixer-track-list">
        {tracks.map((track) => {
          const active = selected.has(track.id);
          const isMuted = muted.has(track.id);
          const isSolo = solo.has(track.id);
          const volume = volumes[track.id] ?? 0.86;
          return (
            <Fragment key={track.id}>
            <div className={`mixer-track mixer-track-desktop ${active ? "is-active" : ""}`}>
              <div className="mixer-track-state-controls" role="group" aria-label={`${track.label} playback state`}>
                <button
                  type="button"
                  className={`mixer-toggle mixer-select-toggle ${active ? "is-on" : ""}`}
                  aria-label={`Include ${track.label} in playback`}
                  aria-pressed={active}
                  title="Include track"
                  onClick={() => toggleSelected(track.id)}
                ><i style={{ background: track.color }} /></button>
                <button
                  type="button"
                  className={`mixer-toggle ${isMuted ? "is-on" : ""}`}
                  onClick={() => toggleSet(track.id, muted, setMuted)}
                  aria-pressed={isMuted}
                  aria-label={`Mute ${track.label}`}
                  title="Mute"
                >M</button>
                <button
                  type="button"
                  className={`mixer-toggle solo ${isSolo ? "is-on" : ""}`}
                  onClick={() => toggleSolo(track.id)}
                  aria-pressed={isSolo}
                  aria-label={`Solo ${track.label}`}
                  title="Solo"
                >S</button>
              </div>
              <strong>{track.label}</strong>
              <span className="mixer-track-kind">{track.kind === "mix" ? "MIX" : "STEM"}</span>
              <TrackWaveform track={track} position={position} duration={duration} onSeek={seek} />
              <input
                className="mixer-volume"
                type="range"
                min={0}
                max={1}
                step={0.01}
                value={volume}
                aria-label={`${track.label} volume`}
                onChange={(event) => {
                  const next = Number(event.target.value);
                  setVolumes((current) => ({ ...current, [track.id]: next }));
                  volumesRef.current = { ...volumesRef.current, [track.id]: next };
                  syncAudioGraph();
                }}
              />
              <span className="mixer-db">{volume === 0 ? "−∞" : `${Math.round(20 * Math.log10(volume))}`} dB</span>
              <span className="mixer-guitar-split-slot">
                {track.canSplitGuitars && onSplitGuitars && (
                  <button
                    type="button"
                    className="mixer-guitar-split"
                    disabled={transcriptionDisabled}
                    onClick={() => onSplitGuitars(track)}
                    title="Separate this guitar track into lead and rhythm guitars"
                  >
                    SPLIT GUITARS
                  </button>
                )}
              </span>
              <span className="mixer-piano-model-slot">
                {track.kind === "stem" && track.stemName === "piano" && (
                  <label
                    className={`mixer-model-switch ${transcriptionBackendFor(track) === "high_resolution_piano" ? "is-specialized" : ""}`}
                    title="Choose the model used only when transcribing this Piano track"
                  >
                    <input
                      type="checkbox"
                      role="switch"
                      aria-label="Use specialized piano model"
                      checked={transcriptionBackendFor(track) === "high_resolution_piano"}
                      disabled={transcriptionDisabled}
                      onChange={() => togglePianoBackend(track)}
                    />
                    <span>
                      {transcriptionBackendFor(track) === "high_resolution_piano"
                        ? "PIANO AI"
                        : "MUSCRIPTOR"}
                    </span>
                    <i aria-hidden="true"><b /></i>
                  </label>
                )}
              </span>
              {onSelectTranscription && (
                <button
                  type="button"
                  className={`mixer-transcribe ${transcriptionSourceId === track.id ? "is-selected" : ""}`}
                  disabled={transcriptionDisabled}
                  onClick={() => onSelectTranscription(track, transcriptionBackendFor(track))}
                  title={`Use ${track.label} as the source for the next transcription`}
                >
                  {transcriptionSourceId === track.id ? "MIDI SOURCE" : "TRANSCRIBE"}
                </button>
              )}
              {track.mp3ExportUrl && (
                <button
                  type="button"
                  className="mixer-export"
                  disabled={exporting === track.id}
                  onClick={() => exportMp3(track)}
                  title={`Download ${track.label} as MP3`}
                >
                  {exporting === track.id ? "…" : "MP3 ↓"}
                </button>
              )}
            </div>
            <article className={`mixer-track-mobile ${active ? "is-active" : ""}`}>
              <header>
                <div className="mixer-track-state-controls" role="group" aria-label={`${track.label} playback state`}>
                  <button
                    type="button"
                    className={`mixer-toggle mixer-select-toggle ${active ? "is-on" : ""}`}
                    aria-label={`Include ${track.label} in playback`}
                    aria-pressed={active}
                    onClick={() => toggleSelected(track.id)}
                  ><i style={{ background: track.color }} /></button>
                  <button type="button" className={`mixer-toggle ${isMuted ? "is-on" : ""}`} aria-label={`Mute ${track.label}`} aria-pressed={isMuted} onClick={() => toggleSet(track.id, muted, setMuted)}>M</button>
                  <button type="button" className={`mixer-toggle solo ${isSolo ? "is-on" : ""}`} aria-label={`Solo ${track.label}`} aria-pressed={isSolo} onClick={() => toggleSolo(track.id)}>S</button>
                </div>
                <div><strong>{track.label}</strong><small>{track.kind === "mix" ? "Original mix" : "Separated track"}</small></div>
                <button
                  type="button"
                  className="mixer-mobile-menu-button"
                  aria-label={`${track.label} options`}
                  aria-expanded={openTrackMenu === track.id}
                  onClick={() => setOpenTrackMenu((current) => current === track.id ? null : track.id)}
                >•••</button>
              </header>
              <TrackWaveform track={track} position={position} duration={duration} onSeek={seek} />
              <label className="mixer-mobile-volume">
                <span>Volume</span>
                <input
                  type="range"
                  min={0}
                  max={1}
                  step={0.01}
                  value={volume}
                  aria-label={`${track.label} volume`}
                  onChange={(event) => {
                    const next = Number(event.target.value);
                    setVolumes((current) => ({ ...current, [track.id]: next }));
                    volumesRef.current = { ...volumesRef.current, [track.id]: next };
                    syncAudioGraph();
                  }}
                />
                <output>{volume === 0 ? "−∞" : `${Math.round(20 * Math.log10(volume))}`} dB</output>
              </label>
              {openTrackMenu === track.id && (
                <>
                  <button type="button" className="mobile-track-scrim" aria-label="Close track options" onClick={() => setOpenTrackMenu(null)} />
                  <section ref={trackSheetRef} className="mobile-track-sheet" role="dialog" aria-modal="true" aria-label={`${track.label} options`}>
                    <header><strong>{track.label}</strong><button type="button" onClick={() => setOpenTrackMenu(null)} aria-label="Close options">×</button></header>
                    {track.canSplitGuitars && onSplitGuitars && <button type="button" disabled={transcriptionDisabled} onClick={() => { onSplitGuitars(track); setOpenTrackMenu(null); }}>Split into lead and rhythm guitars</button>}
                    {track.kind === "stem" && track.stemName === "piano" && (
                      <label className="mobile-piano-model-switch">
                        <span><strong>Piano model</strong><small>{transcriptionBackendFor(track) === "high_resolution_piano" ? "Specialized piano AI" : "MuScriptor"}</small></span>
                        <input
                          type="checkbox"
                          role="switch"
                          aria-label="Use specialized piano model"
                          checked={transcriptionBackendFor(track) === "high_resolution_piano"}
                          disabled={transcriptionDisabled}
                          onChange={() => togglePianoBackend(track)}
                        />
                        <i aria-hidden="true"><b /></i>
                      </label>
                    )}
                    {onSelectTranscription && <button type="button" disabled={transcriptionDisabled} onClick={() => { onSelectTranscription(track, transcriptionBackendFor(track)); setOpenTrackMenu(null); }}>{track.kind === "stem" ? "Transcribe this track now" : transcriptionSourceId === track.id ? "Selected transcription source" : "Use for multi-instrument transcription"}</button>}
                    {track.mp3ExportUrl && <button type="button" disabled={exporting === track.id} onClick={() => exportMp3(track)}>{exporting === track.id ? "Preparing MP3…" : "Download MP3"}</button>}
                  </section>
                </>
              )}
            </article>
            <audio
                ref={(element) => {
                  if (element) audioRefs.current.set(track.id, element);
                  else audioRefs.current.delete(track.id);
                }}
                crossOrigin="anonymous"
                src={track.url}
                preload="metadata"
                onLoadedMetadata={(event) => {
                  const audio = event.currentTarget;
                  const trackDuration = audio.duration;
                  audio.volume = 1;
                  audio.playbackRate = 1;
                  audio.preservesPitch = false;
                  if (Number.isFinite(trackDuration)) {
                    setDuration((current) => Math.max(current, trackDuration));
                  }
                }}
              />
            </Fragment>
          );
        })}
      </div>
      {error && <p className="studio-inline-error">{error}</p>}
    </div>
  );
}
