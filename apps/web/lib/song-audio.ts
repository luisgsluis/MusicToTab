/**
 * Reproduce las pistas de una canción a la vez y a la hora exacta.
 *
 * No usa `<audio>`: seis elementos se desfasan entre sí, y corregirlos en un iPad es una cadena de
 * saltos que deja la canción cortada o muda. Aquí cada pista se lee a trozos, y cada trozo se
 * programa en el reloj del audio. Al parar o quitar una pista se paran sus trozos: no queda nada
 * que pueda seguir sonando por su cuenta.
 */

export interface SongTrack {
  id: string;
  label: string;
  url: string;
}

export interface Click {
  time: number;
  label: number;
  accent: boolean;
}

export interface PlayOptions {
  /** Segundo de la canción por el que empieza la música. */
  from: number;
  /** Compás de entrada: ocupa desde `start` hasta que empieza la música. */
  lead?: { start: number; clicks: Click[] };
  onProgress?: (ready: number, total: number) => void;
}

interface Options {
  duration?: number;
  semitones?: number;
  /** Los enlaces del audio caducan: con la página abierta mucho rato hay que pedir otro. */
  freshUrl?: (id: string) => Promise<string | null>;
  /** El sistema ha cortado el audio (una llamada, otra aplicación, la pantalla bloqueada). */
  onInterrupted?: () => void;
  onError?: (error: Error) => void;
}

const CHUNK_SECONDS = 5;
const AHEAD_SECONDS = 15;
/** Los trozos se solapan un instante: el navegador los remuestrea por separado y se oiría la junta. */
const SEAM_SECONDS = 0.01;
const FADE = 0.03;
const CACHE_BYTES = 160 * 1024 * 1024;
const IDLE_MS = 60_000;

const sleep = (ms: number) => new Promise<void>((resolve) => window.setTimeout(resolve, ms));

// --- salida de audio ---------------------------------------------------------------------------

let shared: AudioContext | null = null;
let idleTimer = 0;
const sounding = new Set<object>();
let stopOther: (() => void) | null = null;

function claimSpeaker() {
  try {
    // Sin esto, el modo silencio del iPad deja muda la página.
    const session = (navigator as { audioSession?: { type: string } }).audioSession;
    if (session) session.type = "playback";
  } catch {
    // Navegador sin sesión de audio.
  }
}

/** Solo suena un reproductor: el que empieza calla al que estuviera sonando. */
export function takeStage(stop: () => void) {
  claimSpeaker();
  const previous = stopOther;
  stopOther = stop;
  if (previous && previous !== stop) previous();
}

function openContext(): AudioContext {
  claimSpeaker();
  if (!shared || shared.state === "closed") shared = new AudioContext();
  // Safari puede no contestar nunca: se mira el reloj, no la promesa.
  shared.resume().catch(() => undefined);
  return shared;
}

async function isRunning(context: AudioContext, timeout: number): Promise<boolean> {
  const from = context.currentTime;
  const limit = performance.now() + timeout;
  while (performance.now() < limit) {
    if (context.state === "running" && context.currentTime > from) return true;
    await sleep(15);
  }
  return false;
}

/**
 * Hay que llamarla dentro del toque del usuario: si no, iPad no deja sonar nada. Tras una
 * interrupción, Safari puede decir que suena con el reloj parado; entonces se abre otra salida.
 */
export async function wakeAudio(): Promise<AudioContext> {
  window.clearTimeout(idleTimer);
  const context = openContext();
  if (await isRunning(context, 1_000)) return context;
  if (shared === context) {
    shared = null;
    context.close().catch(() => undefined);
  }
  const other = openContext();
  if (await isRunning(other, 2_000)) return other;
  throw new Error("The device did not let the audio start. Press Play again.");
}

function restAudio() {
  window.clearTimeout(idleTimer);
  idleTimer = window.setTimeout(() => {
    if (sounding.size === 0) shared?.suspend().catch(() => undefined);
  }, IDLE_MS);
}

// --- lectura de las pistas ---------------------------------------------------------------------

interface WavFormat {
  dataStart: number;
  frames: number;
  rate: number;
  channels: number;
  frameBytes: number;
  sample: (view: DataView, offset: number) => number;
}

const SAMPLES: Record<string, WavFormat["sample"]> = {
  "1:16": (view, offset) => view.getInt16(offset, true) / 0x8000,
  "1:24": (view, offset) =>
    ((view.getInt8(offset + 2) << 16) | view.getUint16(offset, true)) / 0x800000,
  "1:32": (view, offset) => view.getInt32(offset, true) / 0x80000000,
  "3:32": (view, offset) => view.getFloat32(offset, true),
};

/** Cabecera de un WAV sin comprimir. Con cualquier otra cosa, null: lo descodifica el navegador. */
export function parseWav(data: ArrayBuffer): WavFormat | null {
  const view = new DataView(data);
  const text = (offset: number) =>
    String.fromCharCode(...new Uint8Array(data, offset, 4));
  if (data.byteLength < 44 || text(0) !== "RIFF" || text(8) !== "WAVE") return null;
  let format: Omit<WavFormat, "dataStart" | "frames"> | null = null;
  let offset = 12;
  while (offset + 8 <= data.byteLength) {
    const size = view.getUint32(offset + 4, true);
    const body = offset + 8;
    if (text(offset) === "fmt " && body + 16 <= data.byteLength) {
      let code = view.getUint16(body, true);
      if (code === 0xfffe && size >= 26 && body + 26 <= data.byteLength) {
        code = view.getUint16(body + 24, true);
      }
      const channels = view.getUint16(body + 2, true);
      const sample = SAMPLES[`${code}:${view.getUint16(body + 14, true)}`];
      if (!sample || channels === 0) return null;
      format = {
        channels,
        rate: view.getUint32(body + 4, true),
        frameBytes: view.getUint16(body + 12, true),
        sample,
      };
    } else if (text(offset) === "data") {
      if (!format || format.rate < 8_000 || format.rate > 96_000) return null;
      return { ...format, dataStart: body, frames: Math.floor(size / format.frameBytes) };
    }
    offset = body + size + (size % 2);
  }
  return null;
}

/** Trozos ya bajados, de todas las pistas: volver a un compás no los pide otra vez. */
class ChunkCache {
  private items = new Map<string, { bytes: number; value: unknown }>();
  private bytes = 0;

  get<T>(key: string): T | undefined {
    const item = this.items.get(key);
    if (!item) return undefined;
    this.items.delete(key);
    this.items.set(key, item);
    return item.value as T;
  }

  set(key: string, value: unknown, bytes: number) {
    this.bytes += bytes - (this.items.get(key)?.bytes ?? 0);
    this.items.delete(key);
    this.items.set(key, { bytes, value });
    for (const [old, item] of this.items) {
      if (this.bytes <= CACHE_BYTES || old === key) break;
      this.items.delete(old);
      this.bytes -= item.bytes;
    }
  }
}

const cache = new ChunkCache();

class TrackReader {
  /** Lo que dura un trozo. Un MP3 se descodifica entero: es un solo trozo. */
  chunkSeconds = CHUNK_SECONDS;
  duration = 0;
  private url: string;
  private wav: WavFormat | null = null;
  private opening: Promise<void> | null = null;
  private loading = new Map<number, Promise<AudioBuffer>>();

  constructor(
    private track: SongTrack,
    private options: Options,
  ) {
    this.url = track.url;
  }

  open(): Promise<void> {
    if (!this.opening) {
      this.opening = this.readHeader();
      this.opening.catch(() => {
        this.opening = null;
      });
    }
    return this.opening;
  }

  private async fetch(range?: [number, number]): Promise<Response> {
    let failure: unknown = null;
    for (let attempt = 0; attempt < 3; attempt += 1) {
      if (attempt > 0) await sleep(400 * attempt);
      try {
        const response = await fetch(this.url, {
          // Safari mezcla en su caché trozos distintos del mismo fichero.
          cache: "no-store",
          ...(range && { headers: { Range: `bytes=${range[0]}-${range[1]}` } }),
        });
        if (response.ok) return response;
        failure = new Error(`Could not load ${this.track.label}`);
        const url = await this.options.freshUrl?.(this.track.id);
        if (url) this.url = url;
      } catch (caught) {
        failure = caught;
      }
    }
    throw failure instanceof Error && failure.message.startsWith("Could not load")
      ? failure
      : new Error(`Could not load ${this.track.label}`);
  }

  private async readHeader() {
    const response = await this.fetch([0, 65_535]);
    const head = await response.arrayBuffer();
    const wav = parseWav(head);
    if (wav) {
      this.wav = wav;
      this.duration = wav.frames / wav.rate;
      // El servidor no entiende de trozos y lo ha mandado entero.
      if (response.status !== 206) this.keepWhole(head, wav);
      return;
    }
    const data = response.status === 206 ? await (await this.fetch()).arrayBuffer() : head;
    const buffer = await this.decode(data);
    this.duration = buffer.duration;
    this.chunkSeconds = Number.POSITIVE_INFINITY;
    cache.set(this.key(0), buffer, buffer.length * buffer.numberOfChannels * 4);
  }

  private keepWhole(data: ArrayBuffer, wav: WavFormat) {
    const step = Math.round(this.chunkSeconds * wav.rate);
    for (let index = 0; index * step < wav.frames; index += 1) {
      const [from, to] = this.frames(index, wav);
      const part = data.slice(
        wav.dataStart + from * wav.frameBytes,
        wav.dataStart + to * wav.frameBytes,
      );
      cache.set(this.key(index), part, part.byteLength);
    }
  }

  private async decode(data: ArrayBuffer): Promise<AudioBuffer> {
    // Una canción muy larga descodificada entera no cabe en la memoria de una tableta.
    const rate = (this.options.duration ?? 0) > 600 ? 24_000 : 44_100;
    let decoder: BaseAudioContext;
    try {
      decoder = new OfflineAudioContext(2, 1, rate);
    } catch {
      decoder = new OfflineAudioContext(2, 1, 44_100);
    }
    try {
      return await decoder.decodeAudioData(data);
    } catch {
      throw new Error(`Could not read ${this.track.label}`);
    }
  }

  private key(index: number) {
    return `${this.track.id}:${index}`;
  }

  private frames(index: number, wav: WavFormat): [number, number] {
    const step = Math.round(this.chunkSeconds * wav.rate);
    const seam = Math.round(SEAM_SECONDS * wav.rate);
    return [index * step, Math.min(wav.frames, (index + 1) * step + seam)];
  }

  chunkAt(seconds: number): number {
    return Number.isFinite(this.chunkSeconds)
      ? Math.max(0, Math.floor(seconds / this.chunkSeconds))
      : 0;
  }

  chunkStart(index: number): number {
    return index === 0 ? 0 : index * this.chunkSeconds;
  }

  has(index: number): boolean {
    return index === 0 || this.chunkStart(index) < this.duration;
  }

  read(index: number): Promise<AudioBuffer> {
    const known = this.loading.get(index);
    if (known) return known;
    const loading = this.readChunk(index).finally(() => this.loading.delete(index));
    this.loading.set(index, loading);
    return loading;
  }

  private async readChunk(index: number): Promise<AudioBuffer> {
    await this.open();
    const wav = this.wav;
    if (!wav) {
      const whole = cache.get<AudioBuffer>(this.key(0));
      if (whole) return whole;
      const buffer = await this.decode(await (await this.fetch()).arrayBuffer());
      cache.set(this.key(0), buffer, buffer.length * buffer.numberOfChannels * 4);
      return buffer;
    }
    const [from, to] = this.frames(index, wav);
    let data = cache.get<ArrayBuffer>(this.key(index));
    if (!data) {
      const first = wav.dataStart + from * wav.frameBytes;
      const last = wav.dataStart + to * wav.frameBytes - 1;
      if (last < first) return new AudioBuffer({ length: 1, sampleRate: wav.rate });
      const response = await this.fetch([first, last]);
      data = await response.arrayBuffer();
      if (response.status !== 206) data = data.slice(first, last + 1);
      cache.set(this.key(index), data, data.byteLength);
    }
    return this.toBuffer(data, wav, index > 0, to < wav.frames);
  }

  private toBuffer(data: ArrayBuffer, wav: WavFormat, fadeIn: boolean, fadeOut: boolean) {
    const length = Math.max(1, Math.floor(data.byteLength / wav.frameBytes));
    const channels = Math.min(2, wav.channels);
    const buffer = new AudioBuffer({ length, sampleRate: wav.rate, numberOfChannels: channels });
    const view = new DataView(data);
    const width = wav.frameBytes / wav.channels;
    const seam = Math.min(length, Math.round(SEAM_SECONDS * wav.rate));
    for (let channel = 0; channel < channels; channel += 1) {
      const output = buffer.getChannelData(channel);
      let offset = channel * width;
      for (let frame = 0; offset + width <= data.byteLength; frame += 1) {
        output[frame] = wav.sample(view, offset);
        offset += wav.frameBytes;
      }
      for (let frame = 0; frame < seam; frame += 1) {
        if (fadeIn) output[frame] *= frame / seam;
        if (fadeOut) output[length - seam + frame] *= 1 - frame / seam;
      }
    }
    return buffer;
  }
}

// --- reproducción ------------------------------------------------------------------------------

type StretchNode = import("signalsmith-stretch").SignalsmithStretchNode;

interface Output {
  context: AudioContext;
  /** Aquí entran las pistas. */
  bus: GainNode;
  /** Lo último antes del altavoz: a cero en cuanto se para. */
  level: GainNode;
  analyser: AnalyserNode;
  stretch: StretchNode | null;
  stretchLatency: number;
}

/** Una pista sonando. Al soltarla se paran todos sus trozos, también los que aún se estén bajando. */
class Voice {
  readonly gain: GainNode;
  private sources = new Set<AudioBufferSourceNode>();
  released = false;
  next: number | null = null;
  busy = false;

  constructor(
    private context: AudioContext,
    bus: AudioNode,
    readonly reader: TrackReader,
    readonly from: number,
    volume: number,
  ) {
    this.gain = context.createGain();
    this.gain.gain.value = volume;
    this.gain.connect(bus);
  }

  schedule(buffer: AudioBuffer, when: number, offset: number) {
    const source = this.context.createBufferSource();
    source.buffer = buffer;
    source.connect(this.gain);
    source.onended = () => {
      source.disconnect();
      this.sources.delete(source);
    };
    this.sources.add(source);
    source.start(when, offset);
  }

  release() {
    this.released = true;
    const now = this.context.currentTime;
    this.gain.gain.cancelScheduledValues(0);
    this.gain.gain.setTargetAtTime(0, now, 0.008);
    for (const source of this.sources) source.stop(now + 0.05);
    // No se fía de que el fundido o la parada programada lleguen: se desconecta igualmente.
    window.setTimeout(() => {
      for (const source of this.sources) source.disconnect();
      this.sources.clear();
      this.gain.disconnect();
    }, 60);
  }
}

interface Session {
  /** Segundo cero de la canción en el reloj del audio. */
  origin: number;
  latency: number;
  from: number;
  voices: Map<string, Voice>;
  clicks: OscillatorNode[];
  timer: number;
  started: boolean;
}

export class SongAudio {
  private readers = new Map<string, TrackReader>();
  private mix = new Map<string, number>();
  private semitones: number;
  private output: Output | null = null;
  private session: Session | null = null;
  private closed = false;

  constructor(
    private tracks: SongTrack[],
    private options: Options = {},
  ) {
    this.semitones = options.semitones ?? 0;
  }

  get playing() {
    return this.session?.started === true;
  }

  get analyser() {
    return this.output?.analyser ?? null;
  }

  /** Lo que dura la pista más larga de las ya abiertas. */
  get duration() {
    return Math.max(0, ...[...this.readers.values()].map((reader) => reader.duration));
  }

  /** Segundo de la canción que se está oyendo ahora mismo. */
  get position(): number {
    const session = this.session;
    const context = this.output?.context;
    if (!session?.started || !context) return 0;
    return context.currentTime - session.origin - (context.outputLatency || context.baseLatency || 0);
  }

  private reader(id: string): TrackReader {
    let reader = this.readers.get(id);
    if (!reader) {
      reader = new TrackReader(this.tracks.find((track) => track.id === id)!, this.options);
      this.readers.set(id, reader);
    }
    return reader;
  }

  /** Pistas que suenan, con su volumen. Las demás callan ya, aunque aún se estén bajando. */
  setMix(mix: Map<string, number>) {
    this.mix = new Map([...mix].filter(([id]) => this.tracks.some((track) => track.id === id)));
    const session = this.session;
    if (!session?.started) return;
    const context = this.output!.context;
    for (const [id, voice] of session.voices) {
      const volume = this.mix.get(id);
      if (volume === undefined) {
        voice.release();
        session.voices.delete(id);
      } else {
        voice.gain.gain.setTargetAtTime(volume, context.currentTime, 0.012);
      }
    }
    this.addVoices(session);
    this.pump(session);
  }

  private addVoices(session: Session) {
    const { context, bus } = this.output!;
    for (const [id, volume] of this.mix) {
      if (session.voices.has(id)) continue;
      session.voices.set(id, new Voice(context, bus, this.reader(id), session.from, volume));
    }
  }

  async setSemitones(semitones: number) {
    if (semitones === this.semitones) return;
    const rerouted = semitones === 0 || this.semitones === 0;
    this.semitones = semitones;
    const output = this.output;
    if (!output || !this.session) return;
    // Entrar o salir del transpositor cambia el retraso: se vuelve a empezar donde iba.
    if (rerouted || !output.stretch || !this.session.started) {
      await this.play({ from: this.session.started ? Math.max(0, this.position) : this.session.from });
    } else {
      await this.tune(output);
    }
  }

  private async tune(output: Output) {
    await output.stretch?.schedule({
      active: true,
      output: output.context.currentTime,
      rate: 1,
      semitones: this.semitones,
      tonalityHz: 8_000,
      formantSemitones: 0,
      formantCompensation: true,
      formantBaseHz: 0,
    });
  }

  private async prepareOutput(context: AudioContext): Promise<Output> {
    let output = this.output;
    if (output?.context !== context) {
      this.dropOutput();
      const analyser = context.createAnalyser();
      analyser.fftSize = 4096;
      analyser.minDecibels = -95;
      analyser.maxDecibels = -12;
      analyser.smoothingTimeConstant = 0.42;
      const level = context.createGain();
      level.gain.value = 0;
      analyser.connect(level);
      level.connect(context.destination);
      output = { context, bus: context.createGain(), level, analyser, stretch: null, stretchLatency: 0 };
      this.output = output;
      context.addEventListener("statechange", this.watchContext);
    }
    if (this.semitones !== 0 && !output.stretch) {
      if (!context.audioWorklet) throw new Error("This browser cannot shift audio pitch in real time.");
      const { default: createStretch } = await import("signalsmith-stretch");
      const stretch = await createStretch(context, {
        numberOfInputs: 1,
        numberOfOutputs: 1,
        outputChannelCount: [2],
        channelCount: 2,
        channelCountMode: "explicit",
      });
      await stretch.configure({ preset: "default", splitComputation: true });
      const latency = await stretch.latency();
      if (!output.stretch) {
        output.stretch = stretch;
        output.stretchLatency = latency;
        stretch.connect(output.analyser);
      }
    }
    return output;
  }

  private watchContext = () => {
    if (!this.session?.started || this.output?.context.state === "running") return;
    this.stop();
    this.options.onInterrupted?.();
  };

  private dropOutput() {
    const output = this.output;
    this.output = null;
    if (!output) return;
    output.context.removeEventListener("statechange", this.watchContext);
    output.bus.disconnect();
    output.stretch?.disconnect();
    output.analyser.disconnect();
    output.level.disconnect();
  }

  /**
   * Prepara las pistas y arranca. Hay que llamarlo dentro del toque del usuario. Devuelve false si
   * mientras tanto se paró o se pidió empezar por otro sitio.
   */
  async play({ from, lead, onProgress }: PlayOptions): Promise<boolean> {
    this.stop();
    const waking = wakeAudio();
    const session: Session = {
      origin: 0,
      latency: 0,
      from,
      voices: new Map(),
      clicks: [],
      timer: 0,
      started: false,
    };
    this.session = session;
    sounding.add(session);
    const current = () => this.session === session && !this.closed;
    try {
      const context = await waking;
      if (!current()) return false;
      // La mezcla puede cambiar mientras se cargan: se espera a lo que haya elegido al final.
      const ready = new Set<string>();
      for (;;) {
        const missing = [...this.mix.keys()].filter((id) => !ready.has(id));
        if (missing.length === 0) break;
        onProgress?.(this.mix.size - missing.length, this.mix.size);
        await Promise.all(
          missing.map(async (id) => {
            const reader = this.reader(id);
            await reader.open();
            const index = reader.chunkAt(from);
            if (reader.has(index)) await reader.read(index);
            ready.add(id);
            if (current()) onProgress?.(ready.size, this.mix.size);
          }),
        );
        if (!current()) return false;
      }
      const output = await this.prepareOutput(context);
      if (!current()) return false;
      const { bus, stretch, analyser, level } = output;
      if (this.semitones !== 0) await this.tune(output);
      if (!current()) return false;
      bus.disconnect();
      bus.connect(this.semitones !== 0 && stretch ? stretch : analyser);

      session.latency = this.semitones !== 0 ? output.stretchLatency : 0;
      session.origin = context.currentTime + 0.15 + session.latency - (lead?.start ?? from);
      const startsAt = session.origin + from;
      level.gain.cancelScheduledValues(0);
      level.gain.setValueAtTime(0, context.currentTime);
      level.gain.setValueAtTime(0, startsAt - FADE);
      level.gain.linearRampToValueAtTime(1, startsAt);
      for (const click of lead?.clicks ?? []) this.click(session, context, click);
      session.started = true;
      this.addVoices(session);
      this.pump(session);
      session.timer = window.setInterval(() => this.pump(session), 250);
      return true;
    } catch (caught) {
      if (!current()) return false;
      this.stop();
      throw caught;
    }
  }

  private click(session: Session, context: AudioContext, click: Click) {
    const at = session.origin + click.time;
    const tone = context.createOscillator();
    const envelope = context.createGain();
    tone.frequency.value = click.accent ? 1568 : 1046;
    envelope.gain.setValueAtTime(click.accent ? 0.5 : 0.3, at);
    envelope.gain.exponentialRampToValueAtTime(0.001, at + 0.06);
    tone.connect(envelope).connect(context.destination);
    tone.start(at);
    tone.stop(at + 0.07);
    session.clicks.push(tone);
  }

  /** Va programando los trozos que faltan, con unos segundos de adelanto. */
  private pump(session: Session) {
    if (this.session !== session) return;
    for (const voice of session.voices.values()) void this.feed(session, voice);
  }

  private async feed(session: Session, voice: Voice) {
    if (voice.busy) return;
    voice.busy = true;
    const context = this.output!.context;
    const { reader } = voice;
    const alive = () => this.session === session && !voice.released;
    /** Segundo de la canción que habría que mandar ya al altavoz. */
    const due = () => context.currentTime + 0.03 - session.origin + session.latency;
    try {
      await reader.open();
      while (alive()) {
        const earliest = Math.max(voice.from - FADE, due(), 0);
        voice.next = Math.max(voice.next ?? 0, reader.chunkAt(earliest));
        const index = voice.next;
        if (!reader.has(index) || reader.chunkStart(index) > due() + AHEAD_SECONDS) break;
        const buffer = await reader.read(index);
        if (!alive()) return;
        const offset = Math.max(0, voice.from - FADE, due()) - reader.chunkStart(index);
        const start = Math.max(0, offset);
        if (start < buffer.duration) {
          voice.schedule(
            buffer,
            session.origin - session.latency + reader.chunkStart(index) + start,
            start,
          );
        }
        voice.next = index + 1;
      }
    } catch (caught) {
      if (alive()) this.options.onError?.(caught instanceof Error ? caught : new Error(String(caught)));
    } finally {
      voice.busy = false;
    }
  }

  stop() {
    const session = this.session;
    this.session = null;
    if (!session) return;
    sounding.delete(session);
    window.clearInterval(session.timer);
    const output = this.output;
    if (output) {
      const now = output.context.currentTime;
      output.level.gain.cancelScheduledValues(0);
      output.level.gain.setTargetAtTime(0, now, 0.008);
    }
    for (const voice of session.voices.values()) voice.release();
    session.voices.clear();
    for (const tone of session.clicks) tone.disconnect();
    restAudio();
  }

  close() {
    this.closed = true;
    this.stop();
    const output = this.output;
    // Deja acabar el fundido de la parada.
    if (output) window.setTimeout(() => this.dropOutput(), 80);
  }
}
