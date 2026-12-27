"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import type { Smplr } from "smplr";
import { apiFetch } from "../lib/api";
import { fetchMusicXml, type MusicalEvent } from "../lib/score";

interface OSMDInstance {
  load: (xml: string) => Promise<void>;
  render: () => void;
  clear: () => void;
  zoom: number;
  cursor: {
    show: () => void;
    reset: () => void;
    next: () => void;
    iterator: {
      EndReached: boolean;
      CurrentSourceTimestamp: { RealValue: number };
    };
  };
}

interface Props {
  versionId: string;
  instrument: string;
  tempoBpm: number;
  numerator: number;
}

interface PlaybackEvent {
  source: MusicalEvent;
  startSeconds: number;
  durationSeconds: number;
}

interface Pickup {
  offsetBeats: number;
  lengthBeats: number;
}

interface TimingAnchor {
  scoreBeat: number;
  timeSeconds: number;
}

const SOUNDFONT_INSTRUMENTS: Record<string, { preset: string; label: string }> = {
  piano: { preset: "acoustic_grand_piano", label: "Acoustic piano" },
  guitar: { preset: "acoustic_guitar_steel", label: "Acoustic guitar" },
  bass: { preset: "acoustic_bass", label: "Acoustic bass" },
};

const DRUM_SAMPLE_NAMES: Record<string, string> = {
  kick: "kick",
  snare: "snare",
  hihat_closed: "hihat-close",
  hihat_open: "hihat-open",
  tom_low: "tom-low",
  tom_mid: "mid-tom",
  tom_high: "tom-hi",
  crash: "cymbal",
  ride: "cymbal",
};

function findPickup(events: MusicalEvent[], numerator: number): Pickup | null {
  const pickupBeats = events
    .filter((event) => event.measure === 0 && event.beat !== null)
    .map((event) => event.beat as number);
  if (pickupBeats.length === 0) return null;
  const firstBeat = Math.min(...pickupBeats);
  const offsetBeats = Math.floor((firstBeat - 1) * 4) / 4;
  return { offsetBeats, lengthBeats: Math.max(0, numerator - offsetBeats) };
}

function scoreGlobalBeat(
  event: MusicalEvent,
  numerator: number,
  pickup: Pickup | null,
): number | null {
  if (event.measure === null || event.beat === null) return null;
  if (pickup && event.measure === 0) {
    return event.beat - 1 - pickup.offsetBeats;
  }
  if (pickup) {
    return pickup.lengthBeats + (event.measure - 1) * numerator + (event.beat - 1);
  }
  return (event.measure - 1) * numerator + (event.beat - 1);
}

function median(values: number[]): number {
  const ordered = [...values].sort((left, right) => left - right);
  const middle = Math.floor(ordered.length / 2);
  return ordered.length % 2 === 0
    ? (ordered[middle - 1] + ordered[middle]) / 2
    : ordered[middle];
}

function buildTimingAnchors(
  events: MusicalEvent[],
  numerator: number,
  pickup: Pickup | null,
): TimingAnchor[] {
  const grouped = new Map<string, { scoreBeat: number; times: number[] }>();
  for (const event of events) {
    const scoreBeat = scoreGlobalBeat(event, numerator, pickup);
    if (scoreBeat === null || !Number.isFinite(event.time_seconds)) continue;
    const key = scoreBeat.toFixed(6);
    const group = grouped.get(key) ?? { scoreBeat, times: [] };
    group.times.push(event.time_seconds);
    grouped.set(key, group);
  }
  const anchors = [...grouped.values()]
    .map((group) => ({ scoreBeat: group.scoreBeat, timeSeconds: median(group.times) }))
    .sort((left, right) => left.scoreBeat - right.scoreBeat);

  // Los pequeños cruces producidos por la cuantización no deben hacer retroceder el cursor.
  let lastTime = 0;
  return anchors.map((anchor) => {
    lastTime = Math.max(lastTime, anchor.timeSeconds);
    return { ...anchor, timeSeconds: lastTime };
  });
}

function scoreBeatToSeconds(scoreBeat: number, anchors: TimingAnchor[], tempoBpm: number): number {
  const secondsPerBeat = 60 / tempoBpm;
  if (anchors.length === 0) return Math.max(0, scoreBeat * secondsPerBeat);
  const first = anchors[0];
  if (scoreBeat <= first.scoreBeat) {
    return Math.max(0, first.timeSeconds + (scoreBeat - first.scoreBeat) * secondsPerBeat);
  }
  for (let index = 1; index < anchors.length; index += 1) {
    const right = anchors[index];
    if (scoreBeat > right.scoreBeat) continue;
    const left = anchors[index - 1];
    const fraction = (scoreBeat - left.scoreBeat) / (right.scoreBeat - left.scoreBeat);
    return left.timeSeconds + fraction * (right.timeSeconds - left.timeSeconds);
  }
  const last = anchors[anchors.length - 1];
  return last.timeSeconds + (scoreBeat - last.scoreBeat) * secondsPerBeat;
}

function playbackTiming(event: MusicalEvent): PlaybackEvent {
  const durationSeconds =
    event.type === "drum_hit" ? Math.max(0.05, event.duration_seconds) : event.duration_seconds;
  return {
    source: event,
    // La partitura cuantiza la escritura, pero la interpretación conserva los ataques reales.
    startSeconds: Math.max(0, event.time_seconds),
    durationSeconds: Math.max(0.01, durationSeconds),
  };
}

export default function MidiScorePlayer({
  versionId,
  instrument,
  tempoBpm,
  numerator,
}: Props) {
  const playerIdRef = useRef(`${versionId}-score`);
  const scoreRef = useRef<HTMLDivElement>(null);
  const osmdRef = useRef<OSMDInstance | null>(null);
  const eventsRef = useRef<PlaybackEvent[]>([]);
  const cursorTimesRef = useRef<number[]>([]);
  const instrumentRef = useRef<Smplr | null>(null);
  const scheduledStopsRef = useRef<Array<(time?: number) => void>>([]);
  const audioContextRef = useRef<AudioContext | null>(null);
  const animationRef = useRef<number | null>(null);
  const playbackStartedAtRef = useRef(0);
  const playbackOffsetRef = useRef(0);
  const durationRef = useRef(0);
  const nextCursorRef = useRef(1);
  const lastUiPositionRef = useRef(-1);

  const [expanded, setExpanded] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [loading, setLoading] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [position, setPosition] = useState(0);
  const [duration, setDuration] = useState(0);
  const [sampleProgress, setSampleProgress] = useState<{ loaded: number; total: number } | null>(null);
  const [error, setError] = useState<string | null>(null);

  const cancelScheduledAudio = useCallback(() => {
    if (animationRef.current !== null) {
      window.cancelAnimationFrame(animationRef.current);
      animationRef.current = null;
    }
    const stopAt = audioContextRef.current?.currentTime;
    for (const stop of scheduledStopsRef.current) {
      try {
        stop(stopAt);
      } catch {
        // La nota puede haber terminado o haber sido cancelada ya.
      }
    }
    scheduledStopsRef.current = [];
    if (instrumentRef.current) {
      instrumentRef.current.output.volume = 0;
      instrumentRef.current.stop();
    }
  }, []);

  useEffect(() => {
    const stopForAnotherPlayer = (event: Event) => {
      if ((event as CustomEvent<string>).detail === playerIdRef.current) return;
      cancelScheduledAudio();
      playbackOffsetRef.current = 0;
      setPosition(0);
      setPlaying(false);
    };
    window.addEventListener("mtt-midi-playback-start", stopForAnotherPlayer);
    return () => window.removeEventListener("mtt-midi-playback-start", stopForAnotherPlayer);
  }, [cancelScheduledAudio]);

  useEffect(
    () => () => {
      cancelScheduledAudio();
      osmdRef.current?.clear();
      instrumentRef.current?.dispose();
      audioContextRef.current?.close().catch(() => undefined);
    },
    [cancelScheduledAudio],
  );

  const renderScore = useCallback(async () => {
    if (loaded || !scoreRef.current) return;
    setLoading(true);
    setSampleProgress(null);
    setError(null);
    let pendingInstrument: Smplr | null = null;
    try {
      const context = audioContextRef.current;
      if (!context) throw new Error("The audio engine is not available");
      const effectiveTempoBpm = Number.isFinite(tempoBpm) && tempoBpm > 0 ? tempoBpm : 120;
      const effectiveNumerator = Number.isInteger(numerator) && numerator > 0 ? numerator : 4;
      const [eventPayload, xml, osmdModule, smplrModule] = await Promise.all([
        apiFetch<{ events: MusicalEvent[] }>(
          `/v1/score-versions/${versionId}/events`,
          {},
          true,
        ),
        fetchMusicXml(versionId, false),
        import("opensheetmusicdisplay"),
        import("smplr"),
      ]);
      const musicalEvents = eventPayload.events.filter(
        (event) => event.type === "note" || event.type === "drum_hit",
      );
      const pickup = findPickup(musicalEvents, effectiveNumerator);
      const playable = musicalEvents
        .map((event) => playbackTiming(event))
        .sort((left, right) => left.startSeconds - right.startSeconds);
      if (playable.length === 0) throw new Error("The track contains no playable events");

      eventsRef.current = playable;
      const playbackDuration = Math.max(
        ...playable.map((event) => event.startSeconds + event.durationSeconds),
      );
      durationRef.current = playbackDuration;
      setDuration(playbackDuration);

      const osmd = new osmdModule.OpenSheetMusicDisplay(scoreRef.current, {
        autoResize: true,
        drawingParameters: "compacttight",
        drawTitle: false,
      }) as unknown as OSMDInstance;
      const onLoadProgress = (progress: { loaded: number; total: number }) =>
        setSampleProgress(progress);
      if (instrument === "drums") {
        pendingInstrument = smplrModule.DrumMachine(context, {
          instrument: "TR-808",
          volume: 104,
          onLoadProgress,
        });
      } else {
        const sound = SOUNDFONT_INSTRUMENTS[instrument] ?? SOUNDFONT_INSTRUMENTS.piano;
        pendingInstrument = smplrModule.Soundfont(context, {
          instrument: sound.preset,
          kit: "FluidR3_GM",
          volume: 108,
          onLoadProgress,
        });
      }
      instrumentRef.current = pendingInstrument;
      await Promise.all([osmd.load(xml), pendingInstrument.ready]);
      osmd.zoom = 0.68;
      osmd.render();
      osmd.cursor.show();
      osmd.cursor.reset();
      const timingAnchors = buildTimingAnchors(musicalEvents, effectiveNumerator, pickup);
      const cursorTimes: number[] = [];
      let guard = 0;
      while (!osmd.cursor.iterator.EndReached && guard < 100_000) {
        const scoreBeats = osmd.cursor.iterator.CurrentSourceTimestamp.RealValue * 4;
        cursorTimes.push(scoreBeatToSeconds(scoreBeats, timingAnchors, effectiveTempoBpm));
        osmd.cursor.next();
        guard += 1;
      }
      osmd.cursor.reset();
      cursorTimesRef.current =
        cursorTimes.length > 0
          ? cursorTimes
          : [...new Set(playable.map((event) => event.startSeconds))];
      osmdRef.current = osmd;
      setLoaded(true);
    } catch (caught) {
      pendingInstrument?.dispose();
      if (instrumentRef.current === pendingInstrument) instrumentRef.current = null;
      setError(caught instanceof Error ? caught.message : "Could not prepare MIDI playback");
      throw caught;
    } finally {
      setLoading(false);
      setSampleProgress(null);
    }
  }, [instrument, loaded, numerator, tempoBpm, versionId]);

  function resetCursor(offset: number) {
    const cursor = osmdRef.current?.cursor;
    if (!cursor) return;
    cursor.reset();
    nextCursorRef.current = 1;
    while (
      nextCursorRef.current < cursorTimesRef.current.length &&
      cursorTimesRef.current[nextCursorRef.current] <= offset
    ) {
      cursor.next();
      nextCursorRef.current += 1;
    }
  }

  function scheduleEvent(
    event: PlaybackEvent,
    playbackStart: number,
    offset: number,
  ) {
    const sampledInstrument = instrumentRef.current;
    if (!sampledInstrument) throw new Error("The sampled instrument is not loaded");
    const eventEnd = event.startSeconds + event.durationSeconds;
    if (eventEnd <= offset) return;
    const startsAt = playbackStart + Math.max(0, event.startSeconds - offset);
    const remainingDuration = Math.max(
      0.05,
      eventEnd - Math.max(offset, event.startSeconds),
    );
    const note =
      event.source.type === "drum_hit"
        ? (DRUM_SAMPLE_NAMES[event.source.drum_class ?? ""] ?? "snare")
        : (event.source.pitch_midi ?? 60);
    const stop = sampledInstrument.start({
      note,
      time: startsAt,
      duration: remainingDuration,
      velocity: Math.max(1, Math.min(127, event.source.velocity ?? 80)),
    });
    scheduledStopsRef.current.push(stop);
  }

  function animateCursor() {
    const context = audioContextRef.current;
    const cursor = osmdRef.current?.cursor;
    if (!context || !cursor) return;
    const elapsed = Math.max(
      0,
      Math.min(
        durationRef.current,
        playbackOffsetRef.current + context.currentTime - playbackStartedAtRef.current,
      ),
    );

    while (
      nextCursorRef.current < cursorTimesRef.current.length &&
      cursorTimesRef.current[nextCursorRef.current] <= elapsed + 0.01
    ) {
      if (!cursor.iterator.EndReached) cursor.next();
      nextCursorRef.current += 1;
    }
    if (elapsed - lastUiPositionRef.current >= 0.1 || elapsed >= durationRef.current) {
      setPosition(elapsed);
      lastUiPositionRef.current = elapsed;
    }
    if (elapsed >= durationRef.current) {
      cancelScheduledAudio();
      setPlaying(false);
      playbackOffsetRef.current = 0;
      return;
    }
    animationRef.current = window.requestAnimationFrame(animateCursor);
  }

  async function play() {
    setError(null);
    try {
      let context = audioContextRef.current;
      if (!context || context.state === "closed") {
        context = new AudioContext();
        audioContextRef.current = context;
      }
      await context.resume();
      if (!loaded) await renderScore();
      if (playbackOffsetRef.current >= durationRef.current - 0.01) {
        playbackOffsetRef.current = 0;
      }
      cancelScheduledAudio();
      window.dispatchEvent(
        new CustomEvent<string>("mtt-midi-playback-start", { detail: playerIdRef.current }),
      );
      resetCursor(playbackOffsetRef.current);
      playbackStartedAtRef.current = context.currentTime + 0.06;
      lastUiPositionRef.current = playbackOffsetRef.current - 1;
      if (instrumentRef.current) {
        instrumentRef.current.output.volume = instrument === "drums" ? 104 : 108;
      }
      for (const event of eventsRef.current) {
        scheduleEvent(event, playbackStartedAtRef.current, playbackOffsetRef.current);
      }
      setPlaying(true);
      animationRef.current = window.requestAnimationFrame(animateCursor);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Could not play the MIDI track");
      setPlaying(false);
    }
  }

  function pause() {
    const context = audioContextRef.current;
    if (context) {
      playbackOffsetRef.current = Math.max(
        0,
        Math.min(
          durationRef.current,
          playbackOffsetRef.current + context.currentTime - playbackStartedAtRef.current,
        ),
      );
      setPosition(playbackOffsetRef.current);
    }
    cancelScheduledAudio();
    setPlaying(false);
  }

  async function openAndPlay() {
    if (!audioContextRef.current || audioContextRef.current.state === "closed") {
      audioContextRef.current = new AudioContext();
    }
    void audioContextRef.current.resume();
    setExpanded(true);
    await new Promise<void>((resolve) => window.requestAnimationFrame(() => resolve()));
    await play();
  }

  function restart() {
    cancelScheduledAudio();
    playbackOffsetRef.current = 0;
    setPosition(0);
    resetCursor(0);
    setPlaying(false);
  }

  const soundLabel =
    instrument === "drums"
      ? "Sampled drums"
      : (SOUNDFONT_INSTRUMENTS[instrument]?.label ?? "Sampled instrument");
  const loadingLabel =
    sampleProgress && sampleProgress.total > 0
      ? `Loading ${soundLabel.toLowerCase()} ${sampleProgress.loaded}/${sampleProgress.total}…`
      : `Preparing ${soundLabel.toLowerCase()}…`;

  if (!expanded) {
    return (
      <button type="button" className="secondary" onClick={openAndPlay}>
        ▶ Play (MIDI) and show score
      </button>
    );
  }

  return (
    <div className="midi-score-player">
      <div className="midi-score-controls">
        <button type="button" className="secondary" onClick={playing ? pause : play} disabled={loading}>
          {loading ? loadingLabel : playing ? "❚❚ Pause (MIDI)" : "▶ Play (MIDI)"}
        </button>
        <button type="button" className="secondary" onClick={restart} disabled={!loaded}>
          Restart
        </button>
        <span role="timer" aria-live="off">
          {soundLabel} · {position.toFixed(1)} / {duration.toFixed(1)} s
        </span>
      </div>
      <small className="midi-score-credit">
        Sound: {instrument === "drums" ? (
          <a href="https://github.com/danigb/smplr" target="_blank" rel="noreferrer">
            smplr samples
          </a>
        ) : (
          <a
            href="https://github.com/gleitz/midi-js-soundfonts"
            target="_blank"
            rel="noreferrer"
          >
            FluidR3_GM · CC BY 3.0
          </a>
        )}
      </small>
      {error && <p className="error">{error}</p>}
      <div className="midi-score-sheet" ref={scoreRef} aria-label="Synchronized MIDI score" />
    </div>
  );
}
