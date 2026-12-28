"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { apiFetch } from "../lib/api";
import { engraveScore, splitIntoLines, type ScoreLine } from "../lib/engraving";
import { useModalFocusTrap } from "../lib/modal-focus";
import { soundStart, type Waveform } from "../lib/waveforms";
import { SongAudio, takeStage } from "../lib/song-audio";
import {
  barAt,
  barEnd,
  barStart,
  countIn,
  playheadX,
  type CountIn,
  type PlayAlongTrack,
  type Timeline,
} from "../lib/play-along";

export interface PlayAlongScore {
  versionId: string;
  label: string;
  semitones?: number;
}

interface Props {
  score: PlayAlongScore;
  tracks: PlayAlongTrack[];
  duration?: number;
  /** Lo que suena, con su volumen: empieza con lo elegido en el mezclador. */
  mix: Map<string, number>;
  onMixChange: (mix: Map<string, number>) => void;
  /** Lo que suena cada pista: avisa si lo elegido tarda en entrar. */
  waveforms?: Map<string, Waveform>;
  onSeparate?: () => void;
  /** Enlace nuevo de una pista, si el que había ha caducado. */
  freshUrl?: (trackId: string) => Promise<string | null>;
  onClose: () => void;
}

const DEFAULT_VOLUME = 0.86;

export default function PlayAlong({
  score,
  tracks,
  duration,
  mix,
  onMixChange,
  waveforms,
  onSeparate,
  freshUrl,
  onClose,
}: Props) {
  const [lines, setLines] = useState<ScoreLine[]>([]);
  const [timeline, setTimeline] = useState<Timeline | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [state, setState] = useState<"stopped" | "loading" | "playing">("stopped");
  const [bar, setBar] = useState(0);
  /** Compás desde el que se escucha lo elegido: donde se empezó o donde se cambió la mezcla. */
  const [heardFrom, setHeardFrom] = useState(0);
  const [progress, setProgress] = useState("");
  const [count, setCount] = useState<{ label: number; total: number; accent: boolean } | null>(null);
  const [stage, setStage] = useState({ width: 0, height: 0 });
  const dialogRef = useModalFocusTrap<HTMLDivElement>(true, onClose);
  const stageRef = useRef<HTMLDivElement | null>(null);
  const sheetRef = useRef<HTMLDivElement | null>(null);
  const headRef = useRef<HTMLElement | null>(null);
  const leadHeadRef = useRef<HTMLElement | null>(null);
  const audioRef = useRef<SongAudio | null>(null);
  const frameRef = useRef(0);
  const leadRef = useRef<CountIn | null>(null);
  const barRef = useRef(0);
  const lineRef = useRef(-1);
  const attemptRef = useRef(0);

  // Todas las pistas de la sesión: cambiar la mezcla no puede volver a cargar la partitura.
  const signature = tracks.map((track) => track.id).join("|");
  const tracksRef = useRef(tracks);
  tracksRef.current = tracks;
  const freshUrlRef = useRef(freshUrl);
  freshUrlRef.current = freshUrl;

  useEffect(() => {
    let cancelled = false;
    setError(null);
    (async () => {
      const [timing, engraving] = await Promise.all([
        apiFetch<Timeline>(`/v1/score-versions/${score.versionId}/timeline`, {}, true),
        engraveScore(score.versionId, score.semitones ?? 0),
      ]);
      try {
        if (cancelled) return;
        setLines(splitIntoLines(engraving));
        setTimeline(timing);
      } finally {
        engraving.dispose();
      }
    })().catch((caught) => {
      if (!cancelled) setError(caught instanceof Error ? caught.message : "Could not open the score");
    });
    return () => {
      cancelled = true;
    };
  }, [score.semitones, score.versionId]);

  useEffect(() => {
    if (!timeline) return;
    const audio = new SongAudio(tracksRef.current, {
      duration,
      semitones: timeline.semitones + (score.semitones ?? 0),
      freshUrl: async (id) => (await freshUrlRef.current?.(id)) ?? null,
      onInterrupted: () => haltRef.current(),
      onError: (caught) => setError(caught.message),
    });
    audioRef.current = audio;
    return () => {
      // También si cambian las pistas a mitad (p. ej. al acabar de separarlas).
      attemptRef.current += 1;
      window.cancelAnimationFrame(frameRef.current);
      leadRef.current = null;
      setCount(null);
      setState("stopped");
      audio.close();
      audioRef.current = null;
    };
  }, [duration, score.semitones, signature, timeline]);

  useEffect(() => {
    audioRef.current?.setMix(mix);
  }, [mix, timeline]);

  useEffect(() => {
    const element = stageRef.current;
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect;
      setStage({ width, height });
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  // Tocando nadie roza la pantalla: que no se apague.
  useEffect(() => {
    if (state !== "playing" || !("wakeLock" in navigator)) return;
    let lock: WakeLockSentinel | null = null;
    let released = false;
    navigator.wakeLock
      .request("screen")
      .then((granted) => {
        if (released) void granted.release();
        else lock = granted;
      })
      .catch(() => undefined);
    return () => {
      released = true;
      void lock?.release();
    };
  }, [state]);

  /** Escala para que quepan a la vez la línea que se toca y la siguiente. */
  const layout = useMemo(() => {
    if (lines.length === 0 || stage.width === 0) return null;
    const tallest = Math.max(
      ...lines.map((line, index) => line.height + (lines[index + 1]?.height ?? 0)),
    );
    const scale = Math.min(stage.width / lines[0].width, stage.height / tallest);
    let top = 0;
    const tops = lines.map((line) => {
      const own = top;
      top += line.height * scale;
      return own;
    });
    const places = new Map<number, { line: number; bar: number }>();
    lines.forEach((line, lineIndex) =>
      line.bars.forEach((item, barIndex) =>
        places.set(item.index, { line: lineIndex, bar: barIndex }),
      ),
    );
    return { scale, tops, places, width: lines[0].width * scale };
  }, [lines, stage]);

  /** Pone la barra en un compás impreso y su línea arriba. */
  const showAt = useCallback(
    (printedBar: number, seconds: number, moveHead = true) => {
      const head = headRef.current;
      const sheet = sheetRef.current;
      const place = layout?.places.get(printedBar);
      if (!timeline || !layout || !place || !head || !sheet) return;
      const line = lines[place.line];
      sheet.style.transform = `translate3d(0, ${-layout.tops[place.line]}px, 0)`;
      if (lineRef.current !== place.line) {
        lineRef.current = place.line;
        // Solo la línea que se toca y la siguiente; la anterior se ve mientras sale.
        [...sheet.querySelectorAll<HTMLElement>(".play-along-line")].forEach((element, index) => {
          element.style.visibility =
            index >= place.line - 1 && index <= place.line + 1 ? "visible" : "hidden";
        });
      }
      head.style.opacity = moveHead ? "1" : "0";
      const x = playheadX(timeline.bars[printedBar], line.bars[place.bar], seconds) * layout.scale;
      const y = layout.tops[place.line] + (line.staffTop - 12) * layout.scale;
      head.style.height = `${(line.staffBottom - line.staffTop + 24) * layout.scale}px`;
      head.style.transform = `translate3d(${x}px, ${y}px, 0)`;
    },
    [layout, lines, timeline],
  );

  const goTo = useCallback((next: number) => {
    barRef.current = next;
    setBar(next);
  }, []);

  useEffect(() => {
    if (timeline && state !== "playing") showAt(bar, barStart(timeline.bars[bar]));
  }, [bar, showAt, state, timeline]);

  useEffect(() => {
    if (state !== "playing") setHeardFrom(bar);
  }, [bar, state]);
  useEffect(() => setHeardFrom(barRef.current), [mix]);

  /** Todo lo elegido calla más de dos compases: sin avisar parecería que no funciona. */
  const entry = useMemo(() => {
    if (!timeline || !waveforms || mix.size === 0) return null;
    const { bars } = timeline;
    const seconds = soundStart(waveforms, mix.keys(), barStart(bars[heardFrom]));
    if (seconds === null || seconds <= barEnd(bars[Math.min(heardFrom + 1, bars.length - 1)])) return null;
    const only = mix.size === 1 ? tracks.find((track) => mix.has(track.id)) : undefined;
    const name = !only ? "Mix" : only.kind === "mix" ? "Original" : only.label;
    const time = `${Math.floor(seconds / 60)}:${String(Math.floor(seconds % 60)).padStart(2, "0")}`;
    return { bar: barAt(timeline, seconds + 0.12), text: `${name} starts at ${time}` };
  }, [heardFrom, mix, timeline, tracks, waveforms]);

  const halt = useCallback(() => {
    attemptRef.current += 1;
    window.cancelAnimationFrame(frameRef.current);
    audioRef.current?.stop();
    leadRef.current = null;
    setCount(null);
    setState("stopped");
  }, []);

  const haltRef = useRef(halt);
  haltRef.current = halt;

  // El bucle usa siempre la escala actual, aunque se gire la tableta a mitad.
  const drawRef = useRef<() => void>(() => undefined);
  drawRef.current = () => {
    const audio = audioRef.current;
    const lead = leadRef.current;
    if (!audio || !timeline || !lead) return;
    const seconds = audio.position;
    if (seconds >= barEnd(timeline.bars[timeline.bars.length - 1])) {
      halt();
      goTo(0);
      return;
    }
    if (seconds < lead.end) {
      const passed = lead.clicks.filter((click) => click.time <= seconds + 0.01);
      const click = passed[passed.length - 1];
      setCount((current) =>
        current?.label === click?.label
          ? current
          : click
            ? { label: click.label, total: lead.clicks.length, accent: click.accent }
            : { label: 0, total: lead.clicks.length, accent: false },
      );
      if (lead.printedBar !== null) {
        showAt(lead.printedBar, Math.max(lead.start, seconds));
      } else {
        showAt(barRef.current, lead.end, false);
        const progress = Math.max(0, (seconds - lead.start) / (lead.end - lead.start));
        if (leadHeadRef.current) leadHeadRef.current.style.left = `${progress * 100}%`;
      }
    } else {
      setCount(null);
      const current = Math.max(barRef.current, barAt(timeline, seconds));
      if (current !== barRef.current) goTo(current);
      showAt(current, seconds);
    }
    frameRef.current = window.requestAnimationFrame(() => drawRef.current());
  };

  async function playFrom(start: number) {
    const audio = audioRef.current;
    if (!audio || !timeline) return;
    halt();
    const attempt = attemptRef.current;
    takeStage(halt);
    setError(null);
    setProgress("");
    setState("loading");
    goTo(start);
    const lead = countIn(timeline, start);
    try {
      audio.setMix(mix);
      const started = await audio.play({
        from: lead.end,
        lead,
        onProgress: (ready, total) => {
          if (attempt !== attemptRef.current) return;
          setProgress(total > 1 ? ` ${Math.min(ready + 1, total)}/${total}` : "");
        },
      });
      if (attempt !== attemptRef.current || !started) return;
      leadRef.current = lead;
      setState("playing");
      frameRef.current = window.requestAnimationFrame(() => drawRef.current());
    } catch (caught) {
      if (attempt !== attemptRef.current) return;
      halt();
      setError(caught instanceof Error ? caught.message : "Could not play the tracks");
    }
  }

  function pick(next: number) {
    if (!timeline) return;
    const target = Math.max(0, Math.min(timeline.bars.length - 1, next));
    if (state === "stopped") goTo(target);
    else void playFrom(target);
  }

  function tapScore(event: React.MouseEvent<HTMLDivElement>) {
    if (!layout) return;
    const box = event.currentTarget.getBoundingClientRect();
    const x = (event.clientX - box.left) / layout.scale;
    const y = event.clientY - box.top;
    const lineIndex = layout.tops.findLastIndex((top) => top <= y);
    const line = lines[lineIndex];
    const target = line?.bars.find((item) => x < item.right) ?? line?.bars[line.bars.length - 1];
    if (target) pick(target.index);
  }

  function toggle(track: PlayAlongTrack) {
    const next = new Map(mix);
    if (next.has(track.id)) next.delete(track.id);
    else {
      // El original ya lleva todas las pistas dentro.
      for (const other of tracks) if (other.kind !== track.kind) next.delete(other.id);
      next.set(track.id, DEFAULT_VOLUME);
    }
    onMixChange(next);
  }

  const total = timeline?.bars.length ?? 0;
  const ready = timeline !== null && layout !== null;
  const beats = timeline?.numerator ?? 4;
  const stripActive = state === "playing" && count !== null && leadRef.current?.printedBar === null;

  return (
    <div ref={dialogRef} className="play-along" role="dialog" aria-modal="true" aria-label={`Play along with ${score.label}`}>
      <header className="play-along-top">
        <button type="button" className="play-along-close" onClick={onClose} aria-label="Close the score">×</button>
        <strong title={score.label}>{score.label}</strong>
        <div className="play-along-tracks" role="group" aria-label="What you hear">
          {tracks.map((track) => (
            <button
              key={track.id}
              type="button"
              aria-pressed={mix.has(track.id)}
              className={mix.has(track.id) ? "is-on" : ""}
              onClick={() => toggle(track)}
            >
              <i style={{ background: track.color }} />
              {track.kind === "mix" ? "Original" : track.label}
            </button>
          ))}
          {onSeparate && (
            <button type="button" className="play-along-separate" onClick={onSeparate}>
              + Separate the voice and the instruments
            </button>
          )}
        </div>
      </header>

      <div className={`play-along-count ${stripActive ? "is-active" : ""}`} aria-hidden="true">
        {/* El compás de entrada va aquí, fuera de la partitura, para no mover sus compases. */}
        <div className="play-along-count-staff">
          {Array.from({ length: beats }, (_, index) => (
            <span
              key={index}
              className={count?.label === index + 1 ? "is-now" : ""}
              style={{ left: `${(((index - (stripActive && bar === 0 ? (timeline?.pickup ?? 0) * ((timeline?.denominator ?? 4) / 4) : 0) + beats) % beats) / beats) * 100}%` }}
            >
              {index + 1}
            </span>
          ))}
          <b ref={leadHeadRef} />
        </div>
      </div>
      {entry && bar < entry.bar && !stripActive && (
        <p className="play-along-entry" role="status">
          <span>{entry.text}</span>
          <button type="button" onClick={() => pick(entry.bar)}>Go to bar {entry.bar + 1}</button>
        </p>
      )}

      <div ref={stageRef} className="play-along-stage">
        {error ? (
          <p className="play-along-message" role="alert">{error}</p>
        ) : !ready ? (
          <p className="play-along-message">Preparing the score…</p>
        ) : null}
        <div
          ref={sheetRef}
          className="play-along-sheet"
          style={{ width: layout?.width }}
          onClick={tapScore}
        >
          {layout &&
            lines.map((line, index) => (
              <div
                key={index}
                className="play-along-line"
                style={{ height: line.height * layout.scale, visibility: "hidden" }}
                ref={(element) => {
                  if (element && element.firstChild !== line.svg) element.replaceChildren(line.svg);
                }}
              />
            ))}
          <i ref={headRef} className="play-along-head" />
        </div>
      </div>

      <footer className="play-along-transport">
        <button
          type="button"
          className="play-along-main"
          disabled={!ready}
          onClick={() => (state === "stopped" ? void playFrom(bar) : halt())}
        >
          {state === "stopped" ? "▶ Play" : state === "loading" ? `Loading${progress}…` : "❚❚ Pause"}
        </button>
        <button type="button" disabled={!ready} onClick={() => pick(0)}>⏮ Start</button>
        <button type="button" disabled={!ready || bar === 0} aria-label="Previous bar" onClick={() => pick(bar - 1)}>‹</button>
        <label>
          <span>Bar {bar + 1} of {total || "—"}</span>
          <input
            type="range"
            min={0}
            max={Math.max(0, total - 1)}
            value={bar}
            disabled={!ready}
            aria-label="Bar"
            onChange={(event) => pick(Number(event.target.value))}
          />
        </label>
        <button type="button" disabled={!ready || bar >= total - 1} aria-label="Next bar" onClick={() => pick(bar + 1)}>›</button>
        <small>One bar is counted before you start. Tap any bar to start there.</small>
      </footer>
    </div>
  );
}
