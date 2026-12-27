import type { LineBar } from "./engraving";

export interface TimelineBar {
  number: number;
  /** [negra desde el comienzo del compás, segundo de la canción], hasta el final del compás. */
  points: Array<[number, number]>;
}

export interface Timeline {
  numerator: number;
  denominator: number;
  /** Negras que faltan al primer compás si es una anacrusa. */
  pickup: number;
  /** Lo que está transportada la partitura respecto a la grabación. */
  semitones: number;
  bars: TimelineBar[];
}

export interface Click {
  time: number;
  label: number;
  accent: boolean;
}

/** El compás de entrada: se marca entero y la música empieza justo cuando acaba. */
export interface CountIn {
  start: number;
  end: number;
  clicks: Click[];
  /** Compás impreso sobre el que pasa la barra; sin él se dibuja aparte, fuera de la partitura. */
  printedBar: number | null;
}

export const barStart = (bar: TimelineBar) => bar.points[0][1];
export const barEnd = (bar: TimelineBar) => bar.points[bar.points.length - 1][1];
const barLength = (bar: TimelineBar) => bar.points[bar.points.length - 1][0];

function interpolate(points: Array<[number, number]>, value: number): number {
  for (let i = 1; i < points.length; i += 1) {
    const [fromX, fromY] = points[i - 1];
    const [toX, toY] = points[i];
    if (value <= toX || i === points.length - 1) {
      return toX === fromX ? fromY : fromY + ((value - fromX) / (toX - fromX)) * (toY - fromY);
    }
  }
  return points[0][1];
}

export function countIn(timeline: Timeline, bar: number): CountIn {
  const full = (timeline.numerator * 4) / timeline.denominator;
  const step = 4 / timeline.denominator;
  const compound = timeline.denominator === 8 && timeline.numerator % 3 === 0;
  const end = barStart(timeline.bars[bar]);
  const previous = timeline.bars[bar - 1];
  const printed = previous !== undefined && Math.abs(barLength(previous) - full) < 0.01;
  // Sin un compás entero antes, se cuenta al tempo del primero que lo sea.
  const model =
    timeline.bars.slice(bar).find((item) => Math.abs(barLength(item) - full) < 0.01) ??
    timeline.bars[bar];
  const length = ((barEnd(model) - barStart(model)) / barLength(model)) * full;
  const start = printed ? barStart(previous) : end - length;
  // Una anacrusa entra en su sitio: se cuentan los tiempos que le tocan delante.
  const skipped = bar === 0 ? timeline.pickup : 0;
  const clicks: Click[] = [];
  for (let quarter = 0; quarter < full - 0.001; quarter += step) {
    const place = (skipped + quarter) % full;
    const strong = compound ? place % 1.5 < 0.001 : place < 0.001;
    clicks.push({
      time: printed
        ? interpolate(previous.points, quarter)
        : start + (quarter / full) * length,
      label: Math.floor(place / step + 0.001) + 1,
      accent: strong,
    });
  }
  return { start, end, clicks, printedBar: printed ? bar - 1 : null };
}

/** Compás impreso que suena en un segundo de la canción. */
export function barAt(timeline: Timeline, seconds: number): number {
  let low = 0;
  let high = timeline.bars.length - 1;
  while (low < high) {
    const middle = Math.ceil((low + high) / 2);
    if (barStart(timeline.bars[middle]) <= seconds) low = middle;
    else high = middle - 1;
  }
  return low;
}

/** Dónde va la barra dentro del compás: pasa por cada nota justo cuando suena. */
export function playheadX(bar: TimelineBar, line: LineBar, seconds: number): number {
  const byTime = bar.points.map(([quarter, time]): [number, number] => [time, quarter]);
  const quarter = Math.min(barLength(bar), Math.max(0, interpolate(byTime, seconds)));
  const marks: Array<[number, number]> = line.marks.map((mark) => [mark.quarter, mark.x]);
  if (marks[marks.length - 1][0] < barLength(bar)) marks.push([barLength(bar), line.right]);
  return interpolate(marks, quarter);
}

export interface PlayAlongTrack {
  id: string;
  label: string;
  url: string;
  color: string;
  kind: "mix" | "stem";
}

interface Voice {
  source: AudioBufferSourceNode;
  gain: GainNode;
}

const FADE = 0.03;
// Descodificada, una canción de cuatro minutos ocupa unos 80 MB por pista.
const MEMORY_BUDGET = 350 * 1024 * 1024;

/**
 * Reproduce las pistas desde memoria: con `<audio>` el arranque tarda lo que quiera el navegador y
 * no se podría empezar exactamente al acabar el compás de entrada.
 */
export class PlayAlongAudio {
  private context: AudioContext | null = null;
  private master: GainNode | null = null;
  private bus: GainNode | null = null;
  private latency = 0;
  private buffers = new Map<string, Promise<AudioBuffer>>();
  private voices = new Map<string, Voice>();
  private clicks: OscillatorNode[] = [];
  private audible = new Map<string, number>();
  private origin = 0;
  private songStart = 0;
  private running = 0;

  constructor(
    private tracks: PlayAlongTrack[],
    private duration: number,
    private semitones: number,
  ) {}

  private async open(): Promise<AudioContext> {
    if (this.context) return this.context;
    const context = new AudioContext();
    this.context = context;
    this.bus = context.createGain();
    this.master = context.createGain();
    this.master.connect(context.destination);
    if (this.semitones !== 0) {
      // La partitura está en otro tono: la grabación se lleva al suyo.
      const { default: createStretch } = await import("signalsmith-stretch");
      const node = await createStretch(context, {
        numberOfInputs: 1,
        numberOfOutputs: 1,
        outputChannelCount: [2],
        channelCount: 2,
        channelCountMode: "explicit",
      });
      await node.configure({ preset: "default", splitComputation: true });
      this.latency = await node.latency();
      await node.schedule({
        active: true,
        output: context.currentTime,
        rate: 1,
        semitones: this.semitones,
        tonalityHz: 8_000,
        formantSemitones: 0,
        formantCompensation: true,
        formantBaseHz: 0,
      });
      this.bus.connect(node);
      node.connect(this.master);
    } else {
      this.bus.connect(this.master);
    }
    return context;
  }

  /** Hay que llamarlo dentro del toque del usuario: si no, iPad no deja sonar nada. */
  unlock() {
    if (!this.context) {
      this.opening = this.open();
      this.opening.catch(() => undefined);
    }
    void this.context?.resume();
  }
  private opening: Promise<AudioContext> | null = null;

  private load(id: string): Promise<AudioBuffer> {
    const known = this.buffers.get(id);
    if (known) return known;
    const track = this.tracks.find((item) => item.id === id)!;
    const native = this.context?.sampleRate ?? 44_100;
    const rate =
      [native, 32_000, 24_000].find(
        (value) => value * this.duration * 8 * this.tracks.length <= MEMORY_BUDGET,
      ) ?? 24_000;
    const loading = (async () => {
      const response = await fetch(track.url);
      if (!response.ok) throw new Error(`Could not load ${track.label}`);
      const data = await response.arrayBuffer();
      return new OfflineAudioContext(2, 1, Math.min(rate, native)).decodeAudioData(data);
    })();
    this.buffers.set(id, loading);
    loading.catch(() => this.buffers.delete(id));
    return loading;
  }

  /** Pistas que suenan, con su volumen. Las que falten se cargan. */
  async setMix(mix: Map<string, number>) {
    this.audible = new Map(mix);
    const context = this.context;
    if (!context || !this.running) return;
    for (const [id, voice] of this.voices) {
      voice.gain.gain.setTargetAtTime(mix.get(id) ?? 0, context.currentTime, 0.015);
    }
    const running = this.running;
    await Promise.all(
      [...mix.keys()]
        .filter((id) => !this.voices.has(id))
        .map(async (id) => {
          const buffer = await this.load(id);
          // Pudo pararse o volver a empezar mientras se cargaba.
          if (this.running !== running || this.voices.has(id)) return;
          this.startVoice(id, buffer);
        }),
    );
  }

  private startVoice(id: string, buffer: AudioBuffer) {
    const context = this.context!;
    const from = Math.max(0, this.songStart - FADE, this.songTime(context.currentTime + 0.05 + this.latency));
    if (from >= buffer.duration) return;
    const source = context.createBufferSource();
    source.buffer = buffer;
    const gain = context.createGain();
    gain.gain.value = this.audible.get(id) ?? 0;
    source.connect(gain).connect(this.bus!);
    source.start(Math.max(context.currentTime, this.origin + from - this.latency), from);
    this.voices.set(id, { source, gain });
  }

  private songTime(contextTime: number) {
    return contextTime - this.origin;
  }

  /** Prepara todo, marca el compás de entrada y arranca la música justo al terminar. */
  async play(lead: CountIn): Promise<void> {
    this.stop();
    const running = Date.now() + Math.random();
    this.running = running;
    const context = await (this.opening ??= this.open());
    await context.resume();
    const loaded = await Promise.all(
      [...this.audible.keys()].map(async (id) => [id, await this.load(id)] as const),
    );
    if (this.running !== running) return;
    // Segundo cero de la canción en el reloj del audio.
    this.origin = context.currentTime + 0.2 + this.latency - lead.start;
    this.songStart = lead.end;
    const startsAt = this.origin + lead.end;
    const master = this.master!.gain;
    master.cancelScheduledValues(0);
    master.setValueAtTime(0, context.currentTime);
    master.setValueAtTime(0, startsAt - FADE);
    master.linearRampToValueAtTime(1, startsAt);
    for (const [id, buffer] of loaded) this.startVoice(id, buffer);
    for (const click of lead.clicks) {
      const at = this.origin + click.time;
      const tone = context.createOscillator();
      const envelope = context.createGain();
      tone.frequency.value = click.accent ? 1568 : 1046;
      envelope.gain.setValueAtTime(click.accent ? 0.5 : 0.3, at);
      envelope.gain.exponentialRampToValueAtTime(0.001, at + 0.06);
      tone.connect(envelope).connect(context.destination);
      tone.start(at);
      tone.stop(at + 0.07);
      this.clicks.push(tone);
    }
    this.playing = true;
  }
  playing = false;

  /** Segundo de la canción que se está oyendo ahora mismo. */
  get position(): number {
    const context = this.context;
    if (!context) return 0;
    return this.songTime(context.currentTime) - (context.outputLatency || context.baseLatency || 0);
  }

  stop() {
    this.running = 0;
    this.playing = false;
    for (const { source, gain } of this.voices.values()) {
      source.stop();
      source.disconnect();
      gain.disconnect();
    }
    this.voices.clear();
    for (const tone of this.clicks) {
      tone.stop();
      tone.disconnect();
    }
    this.clicks = [];
  }

  close() {
    this.stop();
    this.buffers.clear();
    const context = this.context;
    this.context = null;
    if (context && context.state !== "closed") void context.close();
  }
}
