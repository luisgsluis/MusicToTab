"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { useAppDialog } from "../../../components/AppDialog";
import ArrangementPanel, {
  Field,
  METERS,
  type ArrangementOptions,
} from "../../../components/ArrangementPanel";
import AudioStemMixer, {
  type AudioMixerTrack,
  type TrackTranscriptionBackend,
} from "../../../components/AudioStemMixer";
import {
  JobCenter,
  JobProgressCapsule,
  TERMINAL_JOB_STATES,
  type StudioJob,
} from "../../../components/JobCenter";
import MidiStudioPlayer from "../../../components/MidiStudioPlayer";
import { ProjectStudioShell } from "../../../components/ProjectStudioShell";
import type { PlayerTrackOption } from "../../../components/SelectableTrackPlayer";
import { StudioNavigation } from "../../../components/StudioNavigation";
import { API_URL, AUTH_DISABLED, apiFetch } from "../../../lib/api";
import { useNetworkStatus } from "../../../lib/network-status";
import { useStudioLayout, useStudioView } from "../../../lib/studio-view";

interface Project {
  id: string;
  title: string;
  settings: Record<string, unknown>;
}
interface Asset {
  id: string;
  kind: string;
  status: string;
  original_filename: string | null;
  stem_name: string | null;
  duration_seconds: number | null;
  parent_asset_id: string | null;
  download_url: string | null;
  meta: Record<string, unknown>;
}
interface ScoreVersion {
  id: string;
  revision: number;
  n_events: number;
  parameters: Record<string, unknown>;
  created_at: string | null;
}
interface Track {
  id: string;
  source_instrument?: string | null;
  instrument: string;
  display_name?: string | null;
  source_type: string;
  model_ref: string | null;
  tuning: string[] | null;
  versions: ScoreVersion[];
}
interface CapabilityProfile {
  available: boolean;
  reason?: string | null;
  separation?: {
    model?: string;
    version?: string;
    device?: { type?: string };
    stems?: string[];
  };
}
interface Capabilities {
  policy: { strict_default: boolean; fallback_requires_opt_in: boolean };
  profiles: { fast: CapabilityProfile; quality: CapabilityProfile };
  transcription_engines?: {
    muscriptor: {
      available: boolean;
      configured: boolean;
      reason?: string | null;
      model: string;
      device: string;
    };
  };
}

const STEM_ORDER = [
  "vocals",
  "piano",
  "bass",
  "drums",
  "guitar",
  "lead_guitar",
  "rhythm_guitar",
  "other",
] as const;
const STEM_LABELS: Record<(typeof STEM_ORDER)[number], string> = {
  vocals: "Vocals",
  piano: "Piano",
  bass: "Bass",
  drums: "Drums",
  guitar: "Guitar",
  lead_guitar: "Lead guitar",
  rhythm_guitar: "Rhythm guitar",
  other: "Other",
};

const INSTRUMENT_LABELS: Record<string, string> = {
  piano: "Piano",
  acoustic_piano: "Acoustic piano",
  electric_piano: "Electric piano",
  guitar: "Guitar",
  acoustic_guitar: "Acoustic guitar",
  clean_electric_guitar: "Clean electric guitar",
  distorted_electric_guitar: "Distorted electric guitar",
  bass: "Bass",
  acoustic_bass: "Acoustic bass",
  electric_bass: "Electric bass",
  drums: "Drums",
  voice: "Voice",
  string_ensemble: "String ensemble",
  synth_strings: "Synth strings",
  brass_section: "Brass section",
  flutes: "Flutes",
};

function instrumentLabel(instrument: string): string {
  return (
    INSTRUMENT_LABELS[instrument] ??
    instrument
      .split("_")
      .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
      .join(" ")
  );
}

type TranscriptionEngine = "muscriptor";
type ProjectAction = "separation" | "transcription" | "arrangement";
type TrackTab = "audio" | "transcriptions";

function computeDeviceLabel(device?: string | null) {
  if (device?.toLowerCase() === "cuda") return "GPU · CUDA";
  if (device?.toLowerCase() === "auto") return "GPU/CPU · AUTO";
  return "CPU";
}

function versionEngine(version: ScoreVersion): TranscriptionEngine | "legacy" {
  if (version.parameters.transcription_engine === "muscriptor") return "muscriptor";
  return "legacy";
}

export default function ProjectPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const projectId = params.id;
  const [project, setProject] = useState<Project | null>(null);
  const [assets, setAssets] = useState<Asset[]>([]);
  const [meter, setMeter] = useState("auto");
  const [jobs, setJobs] = useState<StudioJob[]>([]);
  const [tracks, setTracks] = useState<Track[]>([]);
  const [capabilities, setCapabilities] = useState<Capabilities | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selectedAction, setSelectedAction] = useState<ProjectAction>("separation");
  const [activeTab, setActiveTab] = useState<TrackTab>("audio");
  const [mountedTabs, setMountedTabs] = useState<Set<TrackTab>>(() => new Set(["audio"]));
  const [newArrangementId, setNewArrangementId] = useState<string | null>(null);
  const [transcriptionSourceId, setTranscriptionSourceId] = useState<string | null>(null);
  const [pendingCompletionView, setPendingCompletionView] = useState<"audio" | "midi" | null>(null);
  const sources = useRef<Map<string, EventSource>>(new Map());
  const reconnectTimers = useRef<Map<string, number>>(new Map());
  const watchJobRef = useRef<(jobId: string) => void>(() => undefined);
  const interactionUntil = useRef(0);
  const { askConfirmation, requestText, dialog, dialogOpen } = useAppDialog();
  const { studioView, selectStudioView } = useStudioView();
  const studioLayout = useStudioLayout();
  const { online, reconnected } = useNetworkStatus();

  useEffect(() => {
    if (studioView === "audio") setActiveTab("audio");
    if (studioView === "midi") setActiveTab("transcriptions");
  }, [studioView]);

  useEffect(() => {
    setMountedTabs((current) => {
      if (current.has(activeTab)) return current;
      const next = new Set(current);
      next.add(activeTab);
      return next;
    });
  }, [activeTab]);

  function selectTrackTab(tab: TrackTab) {
    setActiveTab(tab);
    selectStudioView(tab === "audio" ? "audio" : "midi");
  }

  const drawerOpen = studioView === "prepare" || studioView === "jobs";

  useEffect(() => {
    if (studioLayout === "wide" || !drawerOpen) return;
    const handleEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        selectStudioView(activeTab === "audio" ? "audio" : "midi");
      }
    };
    window.addEventListener("keydown", handleEscape);
    return () => window.removeEventListener("keydown", handleEscape);
  }, [activeTab, drawerOpen, selectStudioView, studioLayout]);

  const reload = useCallback(async () => {
    const [a, j, t] = await Promise.all([
      apiFetch<Asset[]>(`/v1/projects/${projectId}/assets`, {}, true),
      apiFetch<StudioJob[]>(`/v1/projects/${projectId}/jobs`, {}, true),
      apiFetch<Track[]>(`/v1/projects/${projectId}/tracks`, {}, true),
    ]);
    setAssets(a);
    setJobs(j);
    setTracks(t);
  }, [projectId]);

  const watchJob = useCallback(
    (jobId: string) => {
      if (sources.current.has(jobId)) return;
      const pendingReconnect = reconnectTimers.current.get(jobId);
      if (pendingReconnect !== undefined) {
        window.clearTimeout(pendingReconnect);
        reconnectTimers.current.delete(jobId);
      }
      let finished = false;
      const es = new EventSource(`${API_URL}/v1/jobs/${jobId}/events`, {
        withCredentials: true,
      });
      es.addEventListener("progress", (ev) => {
        const job = JSON.parse((ev as MessageEvent).data) as StudioJob;
        setJobs((prev) => prev.map((j) => (j.job_id === job.job_id ? job : j)));
        if (TERMINAL_JOB_STATES.has(job.state)) {
          finished = true;
          es.close();
          sources.current.delete(jobId);
          if (job.state === "completed") {
            const targetTab = ["transcription", "renotation"].includes(job.kind) ? "transcriptions" : "audio";
            setActiveTab(targetTab);
            if (!dialogOpen && Date.now() > interactionUntil.current) {
              selectStudioView(targetTab === "audio" ? "audio" : "midi");
            } else {
              setPendingCompletionView(targetTab === "audio" ? "audio" : "midi");
            }
            if (job.kind === "separation") setTranscriptionSourceId(null);
          }
          reload().catch(() => undefined);
        }
      });
      es.onerror = () => {
        es.close();
        sources.current.delete(jobId);
        if (finished || reconnectTimers.current.has(jobId)) return;
        const timer = window.setTimeout(() => {
          reconnectTimers.current.delete(jobId);
          if (!navigator.onLine) return;
          reload()
            .catch(() => undefined)
            .finally(() => watchJobRef.current(jobId));
        }, 2500);
        reconnectTimers.current.set(jobId, timer);
      };
      sources.current.set(jobId, es);
    },
    [dialogOpen, reload, selectStudioView],
  );
  watchJobRef.current = watchJob;

  useEffect(() => {
    apiFetch<Project>(`/v1/projects/${projectId}`, {}, true)
      .then((p) => {
        setProject(p);
        return reload();
      })
      .catch((err) => {
        setError(err instanceof Error ? err.message : "Error");
        if (!AUTH_DISABLED) router.replace("/login");
      });
    apiFetch<Capabilities>("/v1/system/capabilities")
      .then(setCapabilities)
      .catch(() => undefined);
    const current = sources.current;
    const timers = reconnectTimers.current;
    return () => {
      current.forEach((es) => es.close());
      current.clear();
      timers.forEach((timer) => window.clearTimeout(timer));
      timers.clear();
    };
  }, [projectId, router, reload]);

  useEffect(() => {
    if (!online) return;
    jobs.filter((j) => !TERMINAL_JOB_STATES.has(j.state)).forEach((j) => watchJob(j.job_id));
  }, [jobs, online, watchJob]);

  useEffect(() => {
    if (!pendingCompletionView || dialogOpen) return;
    const delay = Math.max(0, interactionUntil.current - Date.now());
    const timer = window.setTimeout(() => {
      selectStudioView(pendingCompletionView);
      setPendingCompletionView(null);
    }, delay);
    return () => window.clearTimeout(timer);
  }, [dialogOpen, pendingCompletionView, selectStudioView]);

  async function startGeneration(
    kind: ProjectAction,
    assetId: string,
    transcriptionBackend: TrackTranscriptionBackend = "muscriptor",
  ) {
    setError(null);
    setBusy("Creating job…");
    try {
      const endpoint =
        kind === "separation"
          ? `/v1/projects/${projectId}/separations`
          : `/v1/projects/${projectId}/transcriptions`;
      const job = await apiFetch<StudioJob>(
        endpoint,
        {
          method: "POST",
          headers: { "Idempotency-Key": crypto.randomUUID() },
          body: JSON.stringify(
            kind === "separation"
              ? {
                  audio_asset_id: assetId,
                  separation_profile: "quality",
                  allow_fallback: false,
                  separation_options: {
                    overlap: 0.25,
                  },
                }
              : {
                  audio_asset_id: assetId,
                  mode: "literal",
                  transcription_engine: "muscriptor",
                  transcription_backend: transcriptionBackend,
                  instruments: [],
                  allow_fallback: false,
                  notation: { quantization: "adaptive", preserve_microtiming: false, meter },
                },
          ),
        },
        true,
      );
      setJobs((prev) => [job, ...prev]);
      await reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unexpected error");
    } finally {
      setBusy(null);
    }
  }

  async function changeMeter() {
    const confirmed = await askConfirmation({
      title: "CHANGE TIME SIGNATURE",
      message:
        "The transcribed tracks will be written again from their saved notes. Piano scores already created keep their own time signature.",
      confirmLabel: "Rewrite scores",
    });
    if (!confirmed) return;
    setError(null);
    setBusy("Rewriting the scores…");
    try {
      const job = await apiFetch<StudioJob>(
        `/v1/projects/${projectId}/meter`,
        { method: "POST", body: JSON.stringify({ meter }) },
        true,
      );
      setJobs((previous) => [job, ...previous]);
      await reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not change the time signature");
    } finally {
      setBusy(null);
    }
  }

  async function createArrangement(options: ArrangementOptions) {
    setError(null);
    setBusy("Writing the piano score…");
    try {
      const track = await apiFetch<Track>(
        `/v1/projects/${projectId}/arrangements`,
        { method: "POST", body: JSON.stringify(options) },
        true,
      );
      setNewArrangementId(track.versions[0]?.id ?? null);
      await reload();
      selectTrackTab("transcriptions");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create the piano score");
    } finally {
      setBusy(null);
    }
  }

  function selectTranscriptionSource(
    track: AudioMixerTrack,
    backend: TrackTranscriptionBackend,
  ) {
    setSelectedAction("transcription");
    setTranscriptionSourceId(track.id);
    if (track.kind === "stem") {
      if (muscriptorCapability?.available !== true) {
        setError(
          muscriptorCapability?.reason ?? "MuScriptor is not ready",
        );
        return;
      }
      void startGeneration("transcription", track.id, backend).finally(() =>
        setTranscriptionSourceId(null),
      );
      return;
    }
    selectStudioView("prepare");
  }

  async function splitGuitars(track: AudioMixerTrack) {
    const confirmed = await askConfirmation({
      title: "SPLIT GUITARS",
      message:
        "Separate this Guitar track into Lead guitar and Rhythm guitar? Existing Lead/Rhythm audio tracks will be replaced.",
      confirmLabel: "Split guitars",
    });
    if (!confirmed) return;
    setError(null);
    setBusy("Creating guitar separation…");
    try {
      const job = await apiFetch<StudioJob>(
        `/v1/projects/${projectId}/guitar-separations`,
        {
          method: "POST",
          headers: { "Idempotency-Key": crypto.randomUUID() },
          body: JSON.stringify({ audio_asset_id: track.id }),
        },
        true,
      );
      setJobs((previous) => [job, ...previous]);
      setActiveTab("audio");
      selectStudioView("audio");
      await reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unexpected error");
    } finally {
      setBusy(null);
    }
  }

  async function jobAction(jobId: string, action: "cancel" | "resume") {
    try {
      const job = await apiFetch<StudioJob>(`/v1/jobs/${jobId}/${action}`, { method: "POST" }, true);
      setJobs((prev) => prev.map((j) => (j.job_id === job.job_id ? job : j)));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unexpected error");
    }
  }

  async function deleteJob(jobId: string) {
    const confirmed = await askConfirmation({
      title: "DELETE JOB",
      message: "The job will be removed from history. Generated scores will be kept.",
      confirmLabel: "Delete job",
      tone: "danger",
    });
    if (!confirmed) return;
    try {
      await apiFetch(`/v1/jobs/${jobId}`, { method: "DELETE" }, true);
      setJobs((prev) => prev.filter((j) => j.job_id !== jobId));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unexpected error");
    }
  }

  async function renameTrack(track: PlayerTrackOption) {
    const next = await requestText({
      title: "RENAME TRACK",
      message: "This changes only the visible track name, not its detected musical identity.",
      inputLabel: "TRACK NAME",
      initialValue: track.label,
      confirmLabel: "Save",
    });
    if (!next || next === track.label) return;
    try {
      await apiFetch(
        `/v1/tracks/${track.trackId}`,
        { method: "PATCH", body: JSON.stringify({ display_name: next }) },
        true,
      );
      await reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not rename the track");
    }
  }

  async function assignTrackInstrument(track: PlayerTrackOption, instrument: string) {
    if (instrument === track.instrument) return;
    try {
      await apiFetch(
        `/v1/tracks/${track.trackId}`,
        { method: "PATCH", body: JSON.stringify({ instrument }) },
        true,
      );
      await reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not change the assigned instrument");
    }
  }

  async function deleteTrack(track: PlayerTrackOption) {
    const confirmed = await askConfirmation({
      title: "DELETE TRACK",
      message: `“${track.label}” and its MIDI, score, and exports will be permanently deleted.`,
      confirmLabel: "Delete track",
      tone: "danger",
    });
    if (!confirmed) return;
    try {
      await apiFetch(`/v1/tracks/${track.trackId}`, { method: "DELETE" }, true);
      await reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not delete the track");
    }
  }

  async function renameProject() {
    if (!project) return;
    const next = await requestText({
      title: "RENAME PROJECT",
      message: "The audio and generated tracks will remain linked to this project.",
      inputLabel: "NEW NAME",
      initialValue: project.title,
      confirmLabel: "Save",
    });
    if (!next || next === project.title) return;
    try {
      const updated = await apiFetch<Project>(
        `/v1/projects/${projectId}`,
        { method: "PATCH", body: JSON.stringify({ title: next }) },
        true,
      );
      setProject(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unexpected error");
    }
  }

  async function deleteProject() {
    if (!project) return;
    const confirmed = await askConfirmation({
      title: "DELETE PROJECT",
      message: `“${project.title}”, its audio, and all generated tracks will be deleted.`,
      confirmLabel: "Delete project",
      tone: "danger",
    });
    if (!confirmed) return;
    try {
      await apiFetch(`/v1/projects/${projectId}`, { method: "DELETE" }, true);
      router.replace("/projects");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unexpected error");
    }
  }

  async function setAnalyticsConsent(enabled: boolean) {
    try {
      const updated = await apiFetch<Project>(
        `/v1/projects/${projectId}`,
        { method: "PATCH", body: JSON.stringify({ settings: { analytics_consent: enabled } }) },
        true,
      );
      setProject(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update anonymous metrics");
    }
  }

  if (error && !project) return <p className="error">{error}</p>;
  if (!project) return <p>Loading…</p>;

  const originals = assets.filter((a) => a.kind === "original");
  const stems = assets.filter((a) => a.kind === "stem");
  const configuredAudioId =
    typeof project.settings.fixed_audio_asset_id === "string"
      ? project.settings.fixed_audio_asset_id
      : null;
  const projectAudio =
    originals.find((asset) => asset.id === configuredAudioId) ?? originals.at(0);
  const activeJobs = jobs.filter((job) => !TERMINAL_JOB_STATES.has(job.state));
  const failedJobs = jobs.filter((job) => job.state === "failed");

  const qualityAvailable =
    capabilities === null
      ? null
      : capabilities.profiles.quality.available !== false;
  const muscriptorCapability = capabilities?.transcription_engines?.muscriptor;
  const configuredComputeDevice = muscriptorCapability?.device ?? "cpu";
  const gpuRuntime = configuredComputeDevice.toLowerCase() === "cuda";
  const configuredComputeLabel = computeDeviceLabel(configuredComputeDevice);
  const selectedEngineAvailable =
    selectedAction === "separation"
      ? qualityAvailable === true
      : muscriptorCapability?.available === true;
  const normalizedAudioIds = new Set(
    assets
      .filter(
        (asset) => asset.kind === "normalized" && asset.parent_asset_id === projectAudio?.id,
      )
      .map((asset) => asset.id),
  );
  const separationParents = new Set([
    ...(projectAudio ? [projectAudio.id] : []),
    ...normalizedAudioIds,
  ]);
  const latestAudioStems = new Map<string, Asset>();
  stems
    .filter(
      (stem) =>
        (stem.meta.transcription_engine === "separation" ||
          stem.meta.model === "bs_roformer_sw_6s") &&
        stem.parent_asset_id !== null &&
        separationParents.has(stem.parent_asset_id),
    )
    .forEach((stem) => {
      if (stem.stem_name) latestAudioStems.set(stem.stem_name, stem);
    });
  const guitarStem = latestAudioStems.get("guitar");
  if (guitarStem) {
    stems
      .filter(
        (stem) =>
          stem.parent_asset_id === guitarStem.id &&
          stem.meta.model === "mel_band_roformer_lead_rhythm_guitar_listra92" &&
          (stem.stem_name === "lead_guitar" || stem.stem_name === "rhythm_guitar"),
      )
      .forEach((stem) => latestAudioStems.set(stem.stem_name!, stem));
  }
  const latestMidiByInstrument = new Map<string, PlayerTrackOption>();
  let currentMidiEngine: TranscriptionEngine | "legacy" | null = null;
  tracks.forEach((track) => {
    const isArrangement = track.source_type === "arrangement";
    if (!isArrangement && !track.source_type.startsWith("transcription")) return;
    const latestVersion = track.versions.at(-1);
    if (!latestVersion) return;
    if (!isArrangement) currentMidiEngine = versionEngine(latestVersion);
    latestMidiByInstrument.set(track.id, {
      trackId: track.id,
      versionId: latestVersion.id,
      instrument: track.instrument,
      sourceInstrument: track.source_instrument,
      label: track.display_name?.trim() || instrumentLabel(track.instrument),
      revision: latestVersion.revision,
      nEvents: latestVersion.n_events,
      isArrangement,
    });
  });
  const playerTracks = [...latestMidiByInstrument.values()];
  const currentMeters = [
    ...new Set(
      tracks
        .filter((track) => track.source_type.startsWith("transcription"))
        .map((track) => track.versions.at(-1)?.parameters)
        .filter((params) => params?.numerator && params?.denominator)
        .map((params) => `${params?.numerator}/${params?.denominator}`),
    ),
  ];
  const hasTranscribed = (family: string) =>
    playerTracks.some(
      (track) =>
        !track.isArrangement && (track.sourceInstrument ?? track.instrument).includes(family),
    );

  const stemColors: Record<string, string> = {
    vocals: "#f973a9",
    piano: "#44d7b6",
    bass: "#8b7cff",
    drums: "#ffb454",
    guitar: "#4db8ff",
    lead_guitar: "#44d7b6",
    rhythm_guitar: "#8b7cff",
    other: "#aab5c8",
  };
  const hasDerivedGuitars =
    latestAudioStems.has("lead_guitar") && latestAudioStems.has("rhythm_guitar");
  const audioMixerTracks: AudioMixerTrack[] = [
    ...(projectAudio?.download_url
      ? [
          {
            id: projectAudio.id,
            label: projectAudio.original_filename ?? "Original mix",
            url: projectAudio.download_url,
            color: "#ffcf5a",
            kind: "mix" as const,
            defaultSelected: latestAudioStems.size === 0,
          },
        ]
      : []),
    ...STEM_ORDER.flatMap((name) => {
      // Once the specialized split is complete, Lead guitar and Rhythm guitar
      // replace the aggregate Guitar stem in the mixer. The parent asset stays
      // stored internally so it can retain the split provenance.
      if (name === "guitar" && hasDerivedGuitars) return [];
      const stem = latestAudioStems.get(name);
      return stem?.download_url
        ? [
            {
              id: stem.id,
              label: STEM_LABELS[name],
              url: stem.download_url,
              color: stemColors[name],
              kind: "stem" as const,
              stemName: name,
              defaultSelected: true,
              mp3ExportUrl: `/v1/projects/${projectId}/assets/${stem.id}/exports/mp3`,
              canSplitGuitars: name === "guitar",
            },
          ]
        : [];
    }),
  ];
  const effectiveTranscriptionSourceId = audioMixerTracks.some(
    (track) => track.id === transcriptionSourceId,
  )
    ? transcriptionSourceId
    : projectAudio?.id ?? null;
  const transcriptionSourceLabel =
    audioMixerTracks.find((track) => track.id === effectiveTranscriptionSourceId)?.label ??
    "Original audio";
  const sourcePanelInert =
    studioLayout === "single"
      ? studioView !== "prepare"
      : studioLayout === "drawer"
        ? studioView !== "prepare"
        : studioLayout === "split"
          ? studioView === "jobs"
          : false;
  const tracksPanelInert =
    studioLayout === "single"
      ? studioView !== "audio" && studioView !== "midi"
      : studioLayout === "drawer"
        ? studioView === "prepare" || studioView === "jobs"
        : studioLayout === "split"
          ? studioView === "jobs"
          : false;
  const jobsPanelInert = studioLayout !== "wide" && studioView !== "jobs";

  return (
    <ProjectStudioShell view={studioView}>
      <header className="studio-project-header">
        <div className="studio-title-group">
          <Link href="/projects" aria-label="Back to projects">‹</Link>
          <div>
            <span>PROJECT / {projectId.slice(0, 8).toUpperCase()}</span>
            <h1>{project.title}</h1>
          </div>
        </div>
        <StudioNavigation
          variant="compact"
          activeView={studioView}
          activeTrackView={activeTab === "audio" ? "audio" : "midi"}
          audioCount={audioMixerTracks.length}
          midiCount={playerTracks.length}
          jobCount={activeJobs.length}
          failedJobCount={failedJobs.length}
          onSelect={selectStudioView}
        />
        <div className="studio-header-status">
          <span className="status-chip"><i className={online ? "online" : "offline"} /> {online ? (gpuRuntime ? "GPU RUNTIME" : "LOCAL") : "OFFLINE"}</span>
          <span className="status-chip">{gpuRuntime ? configuredComputeLabel : "CPU · MULTICORE"}</span>
          <span className="status-chip accent">AUDIO + MIDI WORKSPACE</span>
          <details className="studio-menu">
            <summary>Project ▾</summary>
            <div>
              <div className="studio-menu-system">
                <span>SYSTEM INFORMATION</span>
                <strong>{gpuRuntime ? "GPU RUNTIME" : "LOCAL"}</strong>
                <small>{gpuRuntime ? configuredComputeLabel : "CPU · MULTICORE"}</small>
              </div>
              <button type="button" onClick={renameProject}>Rename</button>
              <label>
                <input
                  type="checkbox"
                  checked={project.settings.analytics_consent === true}
                  onChange={(event) => setAnalyticsConsent(event.target.checked)}
                />
                Anonymous metrics
              </label>
              <button type="button" className="danger" onClick={deleteProject}>Delete project</button>
            </div>
          </details>
        </div>
      </header>

      {(!online || reconnected || error || busy) && (
        <div
          className={`studio-notice ${error ? "is-error" : !online ? "is-offline" : reconnected ? "is-reconnected" : ""}`}
          role={error ? "alert" : "status"}
          aria-live="polite"
        >
          <i /> {!online ? "Offline. Jobs and controls will recover when the connection returns." : reconnected ? "Connection restored. Synchronizing jobs…" : error ?? busy}
          {error && <button type="button" onClick={() => setError(null)}>×</button>}
        </div>
      )}

      <div
        className="studio-workspace"
        onPointerDownCapture={() => { interactionUntil.current = Date.now() + 1500; }}
        onInputCapture={() => { interactionUntil.current = Date.now() + 1500; }}
      >
        <button
          type="button"
          className="studio-drawer-scrim"
          aria-label="Close panel"
          onClick={() => selectStudioView(activeTab === "audio" ? "audio" : "midi")}
        />
        <aside
          id="studio-prepare-panel"
          className="studio-panel studio-source-panel"
          aria-label="Prepare"
          aria-hidden={sourcePanelInert || undefined}
          inert={sourcePanelInert || undefined}
        >
          <header className="panel-heading">
            <div><span>01</span><strong>INPUT & PROCESS</strong></div>
            <small>{projectAudio ? "1 FIXED AUDIO" : "NO AUDIO"}</small>
          </header>
          <div className="panel-scroll">
            {projectAudio ? (
              <>
                <div className="studio-fixed-source">
                  <span>SOURCE FILE · FIXED</span>
                  <strong title={projectAudio.original_filename ?? undefined}>
                    {projectAudio.original_filename ?? "Original audio"}
                  </strong>
                   <small>Assigned when the project was created</small>
                </div>
                <div className="source-metadata">
                  <span><b>FORMAT</b>{projectAudio.original_filename?.split(".").at(-1)?.toUpperCase()}</span>
                  <span><b>LENGTH</b>{projectAudio.duration_seconds ? `${projectAudio.duration_seconds.toFixed(1)} s` : "—"}</span>
                  <span><b>STATE</b><em>{projectAudio.status}</em></span>
                </div>

                <div className="engine-selector workflow-selector" role="radiogroup" aria-label="Action">
                  <span>ACTION</span>
                  <label className={selectedAction === "separation" ? "is-active" : ""}>
                    <input type="radio" name="project-action" checked={selectedAction === "separation"} onChange={() => setSelectedAction("separation")} />
                    <i>6S</i><div><strong>SEPARATE</strong><small>Generate six audio tracks</small></div>
                  </label>
                  <label className={selectedAction === "transcription" ? "is-active" : ""}>
                    <input type="radio" name="project-action" checked={selectedAction === "transcription"} onChange={() => { setSelectedAction("transcription"); setTranscriptionSourceId(null); }} />
                    <i>♪</i><div><strong>TRANSCRIBE</strong><small>Generate MIDI tracks</small></div>
                  </label>
                  <label className={selectedAction === "arrangement" ? "is-active" : ""}>
                    <input type="radio" name="project-action" checked={selectedAction === "arrangement"} onChange={() => setSelectedAction("arrangement")} />
                    <i>𝄞</i><div><strong>PIANO SCORE</strong><small>Melody, chords, bass, level and key</small></div>
                  </label>
                </div>

                {selectedAction === "transcription" && (
                  <div className="transcription-source">
                    <span>SOURCE TRACK</span>
                    <strong title={transcriptionSourceLabel}>{transcriptionSourceLabel}</strong>
                    <small>Choose it from the audio tracks tab</small>
                  </div>
                )}
                {selectedAction === "transcription" && (
                  <Field label="TIME SIGNATURE" value={meter} choices={METERS} onChange={setMeter} />
                )}
                {selectedAction === "transcription" && playerTracks.some((track) => !track.isArrangement) && (
                  <div className="meter-rewrite">
                    <button
                      type="button"
                      className="secondary"
                      onClick={() => void changeMeter()}
                      disabled={!!busy || activeJobs.length > 0}
                    >
                      APPLY TO CURRENT SCORES
                    </button>
                    <small>
                      Now in {currentMeters.join(", ") || "4/4"}. Takes seconds, no new transcription.
                    </small>
                  </div>
                )}

                {selectedAction === "arrangement" && (
                  <ArrangementPanel
                    disabled={!!busy || !playerTracks.some((track) => !track.isArrangement)}
                    hasPiano={hasTranscribed("piano")}
                    hasGuitar={hasTranscribed("guitar")}
                    hasVoice={latestAudioStems.has("vocals") || hasTranscribed("voice")}
                    onCreate={(options) => void createArrangement(options)}
                  />
                )}
                {selectedAction === "arrangement" && !playerTracks.some((track) => !track.isArrangement) && (
                  <p className="studio-inline-error">Transcribe the song or its piano first.</p>
                )}

                {selectedAction !== "arrangement" && (<>
                <button
                  type="button"
                  className="process-button"
                  onClick={() =>
                    startGeneration(
                      selectedAction,
                      selectedAction === "separation"
                        ? projectAudio.id
                        : effectiveTranscriptionSourceId ?? projectAudio.id,
                    )
                  }
                  disabled={!!busy || activeJobs.length > 0 || !selectedEngineAvailable}
                >
                  <span>▶</span>{" "}
                  {selectedAction === "separation" ? "START SEPARATION" : "START TRANSCRIPTION"}
                </button>
                <div className={`engine-health ${selectedEngineAvailable ? "is-ready" : ""}`}>
                  <i /> {selectedEngineAvailable ? "ENGINE READY" : "ENGINE UNAVAILABLE"}
                </div>
                </>)}
                {selectedAction === "separation" && capabilities?.profiles.quality.available === false && <p className="studio-inline-error">{capabilities.profiles.quality.reason}</p>}
                {selectedAction === "transcription" && muscriptorCapability?.available !== true && <p className="studio-inline-error">{muscriptorCapability?.reason ?? "MuScriptor is not ready"}</p>}
              </>
            ) : (
              <div className="studio-empty compact">
                This legacy project has no audio. Delete it and create a new one, selecting the
                file during project creation.
              </div>
            )}
          </div>
        </aside>

        <main
          id="studio-tracks-panel"
          className="studio-panel studio-tracks-panel"
          aria-label="Tracks"
          aria-hidden={tracksPanelInert || undefined}
          inert={tracksPanelInert || undefined}
        >
          <header className="tracks-header">
            <div className="studio-tabs">
              <button type="button" className={activeTab === "audio" ? "is-active" : ""} onClick={() => selectTrackTab("audio")}>
                AUDIO TRACKS <b>{audioMixerTracks.length}</b>
              </button>
              <button type="button" className={activeTab === "transcriptions" ? "is-active" : ""} onClick={() => selectTrackTab("transcriptions")}>
                 TRANSCRIPTIONS <b>{playerTracks.length}</b>
              </button>
            </div>
            <div className="tracks-summary">
              <span>
                {activeTab === "audio"
                  ? "MULTITRACK MIXER · BS-ROFORMER"
                   : `MIDI VISUAL LAB · ${currentMidiEngine === "muscriptor" ? "MUSCRIPTOR" : "NO RESULTS"}`}
              </span>
              <i /> 44.1 kHz
            </div>
          </header>
          <div className="tracks-body">
            <div className="studio-track-view" hidden={activeTab !== "audio"}>
              <AudioStemMixer
                  key={`audio-workspace-${audioMixerTracks.map((track) => track.id).join("-")}`}
                  tracks={audioMixerTracks}
                  mixExportUrl={`/v1/projects/${projectId}/exports/audio-mix/mp3`}
                  transcriptionSourceId={effectiveTranscriptionSourceId}
                  transcriptionDisabled={!!busy || activeJobs.length > 0}
                  onSelectTranscription={selectTranscriptionSource}
                  onSplitGuitars={splitGuitars}
                />
            </div>
            {mountedTabs.has("transcriptions") && (
              <div className="studio-track-view" hidden={activeTab !== "transcriptions"}>
                <MidiStudioPlayer
                  key={`midi-${playerTracks.map((track) => `${track.versionId}:${track.instrument}:${track.label}`).join("-")}`}
                  tracks={playerTracks}
                  initialVersionId={newArrangementId}
                  onRenameTrack={renameTrack}
                  onAssignInstrument={assignTrackInstrument}
                  onDeleteTrack={deleteTrack}
                />
              </div>
            )}
          </div>
        </main>

        <aside
          id="studio-jobs-panel"
          className="studio-panel studio-jobs-panel"
          aria-label="Jobs"
          aria-hidden={jobsPanelInert || undefined}
          inert={jobsPanelInert || undefined}
        >
          <JobCenter jobs={jobs} onAction={jobAction} onDelete={deleteJob} />
        </aside>
      </div>

      <JobProgressCapsule job={activeJobs[0] ?? null} onOpen={() => selectStudioView("jobs")} />

      <StudioNavigation
        variant="mobile"
        activeView={studioView}
        activeTrackView={activeTab === "audio" ? "audio" : "midi"}
        audioCount={audioMixerTracks.length}
        midiCount={playerTracks.length}
        jobCount={activeJobs.length}
        failedJobCount={failedJobs.length}
        onSelect={selectStudioView}
      />

      <footer className="studio-statusbar">
        <span><i className="online" /> SYSTEM ONLINE</span>
        <span>{latestAudioStems.size} AUDIO STEMS · BS-ROFORMER</span>
        <span>{playerTracks.length} MIDI TRACKS · {currentMidiEngine === "muscriptor" ? "MUSCRIPTOR" : "—"}</span>
        <span className="push">v0.3 / {gpuRuntime ? "CUDA" : "CPU"}</span>
      </footer>
      {dialog}
    </ProjectStudioShell>
  );
}
