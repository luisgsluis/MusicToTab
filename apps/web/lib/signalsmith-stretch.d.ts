declare module "signalsmith-stretch" {
  export interface SignalsmithStretchSchedule {
    output?: number;
    active?: boolean;
    input?: number;
    rate?: number;
    semitones?: number;
    tonalityHz?: number;
    formantSemitones?: number;
    formantCompensation?: boolean;
    formantBaseHz?: number;
    loopStart?: number;
    loopEnd?: number;
  }

  export interface SignalsmithStretchConfiguration {
    preset?: "default" | "cheaper";
    blockMs?: number | null;
    intervalMs?: number;
    splitComputation?: boolean;
  }

  export interface SignalsmithStretchNode extends AudioWorkletNode {
    readonly inputTime: number;
    configure(configuration: SignalsmithStretchConfiguration): Promise<void>;
    latency(): Promise<number>;
    schedule(change: SignalsmithStretchSchedule): Promise<void>;
    start(change?: number | SignalsmithStretchSchedule): Promise<void>;
    stop(when?: number): Promise<void>;
  }

  export default function createSignalsmithStretch(
    context: AudioContext,
    options?: AudioWorkletNodeOptions,
  ): Promise<SignalsmithStretchNode>;
}
