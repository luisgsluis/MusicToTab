import type { Page, Route } from "@playwright/test";

export const PROJECT_ID = "11111111-1111-4111-8111-111111111111";
export const CREATED_PROJECT_ID = "22222222-2222-4222-8222-222222222222";

const AUDIO_URL = "http://127.0.0.1:3100/fixtures/silence.wav";
const FIXED_AUDIO_ID = "asset-original-0001";
const now = "2026-08-28T10:00:00.000Z";

export const project = {
  id: PROJECT_ID,
  title: "Proyecto responsive con un nombre deliberadamente largo",
  status: "ready",
  created_at: now,
  settings: {
    fixed_audio_asset_id: FIXED_AUDIO_ID,
    analytics_consent: false,
  },
};

const stems = ["vocals", "piano", "bass", "drums", "guitar", "other"];

export const assets = [
  {
    id: FIXED_AUDIO_ID,
    kind: "original",
    status: "ready",
    original_filename:
      "Grabación de ensayo con un nombre de archivo especialmente largo para comprobar truncado.mp3",
    stem_name: null,
    duration_seconds: 248.4,
    parent_asset_id: null,
    download_url: AUDIO_URL,
    meta: {},
  },
  ...stems.map((stem, index) => ({
    id: `asset-stem-${index + 1}`,
    kind: "stem",
    status: "ready",
    original_filename: `${stem}.wav`,
    stem_name: stem,
    duration_seconds: 248.4,
    parent_asset_id: FIXED_AUDIO_ID,
    download_url: AUDIO_URL,
    meta: { transcription_engine: "separation", model: "bs_roformer_sw_6s" },
  })),
];

const instruments = [
  "voice",
  "acoustic_piano",
  "bass",
  "drums",
  "guitar",
  "flutes",
  "brass_section",
];

export const tracks = instruments.map((instrument, index) => ({
  id: `track-${index + 1}`,
  instrument,
  source_type: "transcription_muscriptor",
  model_ref: "muscriptor-medium",
  tuning: instrument === "guitar" ? ["E2", "A2", "D3", "G3", "B3", "E4"] : null,
  versions: [
    {
      id: `version-${index + 1}`,
      revision: 1,
      n_events: 4,
      parameters: { transcription_engine: "muscriptor" },
      created_at: now,
    },
  ],
}));

interface FixtureJob {
  job_id: string;
  kind: string;
  state: string;
  cancel_requested: boolean;
  stage: string | null;
  detail: string | null;
  progress: number;
  retries: number;
  error: string | null;
  estimated_stages: string[];
  stage_results: Record<string, unknown>;
  compute_boot_id: string | null;
  compute_phase: string | null;
  compute_timeline: unknown[];
  created_at: string | null;
  updated_at: string | null;
}

export const jobs: FixtureJob[] = [
  {
    job_id: "job-active-0001",
    kind: "transcription",
    state: "waiting_for_compute",
    cancel_requested: false,
    stage: "preprocess",
    detail: "Preparing the work session…",
    progress: 18,
    retries: 0,
    error: null,
    estimated_stages: ["preprocess", "transcribe", "publish"],
    stage_results: {},
    compute_boot_id: "boot-0001",
    compute_phase: "activation_sent",
    compute_timeline: [],
    created_at: "2026-08-28T09:58:00.000Z",
    updated_at: now,
  },
  {
    job_id: "job-completed-0002",
    kind: "separation",
    state: "completed",
    cancel_requested: false,
    stage: "publish",
    detail: null,
    progress: 100,
    retries: 0,
    error: null,
    estimated_stages: ["preprocess", "separate", "publish"],
    stage_results: { preprocess: {}, separate: {}, publish: {} },
    compute_boot_id: "boot-0000",
    compute_phase: "inference_started",
    compute_timeline: [],
    created_at: "2026-08-28T09:50:00.000Z",
    updated_at: "2026-08-28T09:54:20.000Z",
  },
  {
    job_id: "job-failed-0003",
    kind: "transcription",
    state: "failed",
    cancel_requested: false,
    stage: "transcribe",
    detail: null,
    progress: 66,
    retries: 1,
    error: "Synthetic failure used to validate the recovery design.",
    estimated_stages: ["preprocess", "transcribe", "publish"],
    stage_results: { preprocess: {} },
    compute_boot_id: "boot-0000",
    compute_phase: "inference_started",
    compute_timeline: [],
    created_at: "2026-08-28T09:40:00.000Z",
    updated_at: "2026-08-28T09:43:00.000Z",
  },
];

export const capabilities = {
  policy: { strict_default: true, fallback_requires_opt_in: true },
  profiles: {
    fast: { available: true },
    quality: {
      available: true,
      separation: {
        model: "bs_roformer_sw_6s",
        version: "test",
        device: { type: "cuda" },
        stems,
      },
    },
  },
  transcription_engines: {
    muscriptor: {
      available: true,
      configured: true,
      reason: null,
      model: "medium",
      device: "cuda",
    },
  },
};

function scoreEvents(versionId: string) {
  const trackIndex = Math.max(0, Number(versionId.split("-").at(-1)) - 1);
  const basePitch = 48 + trackIndex * 3;
  const isDrums = instruments[trackIndex] === "drums";
  return {
    events: Array.from({ length: 4 }, (_, index) => ({
      id: `${versionId}-event-${index + 1}`,
      type: isDrums ? "drum_hit" : "note",
      time_seconds: index * 0.75,
      duration_seconds: isDrums ? 0.1 : 0.55,
      pitch_midi: isDrums ? null : basePitch + index * 2,
      velocity: 58 + index * 12,
      drum_class: isDrums ? ["kick", "snare", "closed_hi_hat", "crash"][index] : null,
      tablature:
        instruments[trackIndex] === "guitar" || instruments[trackIndex] === "bass"
          ? { string: (index % 4) + 1, fret: index * 2 }
          : null,
      hand: instruments[trackIndex] === "acoustic_piano" ? (index < 2 ? "left" : "right") : null,
    })),
  };
}

async function fulfillJson(route: Route, value: unknown, status = 200) {
  await route.fulfill({
    status,
    contentType: "application/json",
    body: JSON.stringify(value),
  });
}

export async function installMusicToTabMocks(
  page: Page,
  options: { failUploadOnce?: boolean; initialJobs?: FixtureJob[] } = {},
) {
  let uploadAttempts = 0;
  let currentJobs = (options.initialJobs ?? jobs).map((job) => ({ ...job }));
  let currentTracks = tracks.map((track) => ({ ...track }));

  await page.route("**/fixtures/silence.wav", async (route) => {
    // Cabecera WAV PCM mono, 8 kHz y una muestra silenciosa.
    const wav = Buffer.from(
      "UklGRiYAAABXQVZFZm10IBAAAAABAAEAgB8AAEAfAAABAAgAZGF0YQIAAACAgA==",
      "base64",
    );
    await route.fulfill({ status: 200, contentType: "audio/wav", body: wav });
  });

  await page.route("**/fixtures/upload/**", async (route) => {
    uploadAttempts += 1;
    await new Promise((resolve) => setTimeout(resolve, 250));
    if (options.failUploadOnce && uploadAttempts === 1) {
      await route.fulfill({ status: 500, body: "Synthetic upload failure" });
      return;
    }
    await route.fulfill({ status: 201, body: "" });
  });

  await page.route("**/mock-api/v1/**", async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.replace(/^\/mock-api/, "");
    const method = request.method();

    if (method === "OPTIONS") {
      await route.fulfill({ status: 204 });
      return;
    }
    if (method === "GET" && path === "/v1/auth/csrf") {
      await fulfillJson(route, { token: "fixture-csrf-token" });
      return;
    }
    if (method === "GET" && path === "/v1/projects") {
      await fulfillJson(route, [project]);
      return;
    }
    if (method === "POST" && path === "/v1/projects") {
      const body = request.postDataJSON() as { title?: string; analytics_consent?: boolean };
      await fulfillJson(route, {
        ...project,
        id: CREATED_PROJECT_ID,
        title: body.title ?? "Created project",
        settings: { analytics_consent: body.analytics_consent === true },
      }, 201);
      return;
    }
    if (method === "GET" && path === `/v1/projects/${CREATED_PROJECT_ID}`) {
      await fulfillJson(route, {
        ...project,
        id: CREATED_PROJECT_ID,
        title: "Mi ensayo final",
        settings: { fixed_audio_asset_id: "asset-created-0001", analytics_consent: true },
      });
      return;
    }
    if (method === "PATCH" && path === `/v1/projects/${PROJECT_ID}`) {
      const body = request.postDataJSON() as { title?: string };
      await fulfillJson(route, { ...project, title: body.title ?? project.title });
      return;
    }
    if (method === "DELETE" && (path === `/v1/projects/${PROJECT_ID}` || path === `/v1/projects/${CREATED_PROJECT_ID}`)) {
      await route.fulfill({ status: 204, body: "" });
      return;
    }
    if (method === "POST" && path === `/v1/projects/${CREATED_PROJECT_ID}/uploads`) {
      await new Promise((resolve) => setTimeout(resolve, 100));
      await fulfillJson(route, {
        asset_id: "asset-created-0001",
        upload_url: "http://127.0.0.1:3100/fixtures/upload/asset-created-0001",
        headers: { "Content-Type": "audio/mpeg" },
      }, 201);
      return;
    }
    if (method === "POST" && path === `/v1/projects/${CREATED_PROJECT_ID}/uploads/asset-created-0001/complete`) {
      await fulfillJson(route, { status: "ready" });
      return;
    }
    if (method === "GET" && path === `/v1/projects/${CREATED_PROJECT_ID}/assets`) {
      await fulfillJson(route, [{ ...assets[0], id: "asset-created-0001", parent_asset_id: null }]);
      return;
    }
    if (method === "GET" && path === `/v1/projects/${CREATED_PROJECT_ID}/jobs`) {
      await fulfillJson(route, []);
      return;
    }
    if (method === "GET" && path === `/v1/projects/${CREATED_PROJECT_ID}/tracks`) {
      await fulfillJson(route, []);
      return;
    }
    if (method === "GET" && path === `/v1/projects/${PROJECT_ID}`) {
      await fulfillJson(route, project);
      return;
    }
    if (method === "GET" && path === `/v1/projects/${PROJECT_ID}/assets`) {
      await fulfillJson(route, assets);
      return;
    }
    if (method === "GET" && path === `/v1/projects/${PROJECT_ID}/jobs`) {
      await fulfillJson(route, currentJobs);
      return;
    }
    if (method === "GET" && path === `/v1/projects/${PROJECT_ID}/tracks`) {
      await fulfillJson(route, currentTracks);
      return;
    }
    if (method === "POST" && path === `/v1/projects/${PROJECT_ID}/meter`) {
      const job = {
        ...jobs[0],
        job_id: "job-meter-0004",
        kind: "renotation",
        state: "queued",
        stage: "postprocess",
        detail: "Generating the score…",
        progress: 0,
        compute_phase: null,
        estimated_stages: ["postprocess", "publish"],
      };
      currentJobs = [job, ...currentJobs];
      await fulfillJson(route, job, 202);
      return;
    }
    const trackUpdateMatch = path.match(/^\/v1\/tracks\/(track-\d+)$/);
    if (method === "PATCH" && trackUpdateMatch) {
      const body = request.postDataJSON() as { instrument?: string; display_name?: string };
      currentTracks = currentTracks.map((track) =>
        track.id === trackUpdateMatch[1]
          ? {
              ...track,
              ...(body.instrument ? { instrument: body.instrument } : {}),
              ...(body.display_name ? { display_name: body.display_name } : {}),
            }
          : track,
      );
      await fulfillJson(route, currentTracks.find((track) => track.id === trackUpdateMatch[1]));
      return;
    }
    if (method === "GET" && path === "/v1/system/capabilities") {
      await fulfillJson(route, capabilities);
      return;
    }
    const scoreMatch = path.match(/^\/v1\/score-versions\/(version-\d+)\/events$/);
    if (method === "GET" && scoreMatch) {
      await fulfillJson(route, scoreEvents(scoreMatch[1]));
      return;
    }
    const jobActionMatch = path.match(/^\/v1\/jobs\/([^/]+)\/(cancel|resume)$/);
    if (method === "POST" && jobActionMatch) {
      const [, jobId, action] = jobActionMatch;
      currentJobs = currentJobs.map((job) => {
        if (job.job_id !== jobId) return job;
        if (action === "cancel") return { ...job, cancel_requested: true };
        return {
          ...job,
          state: "queued",
          cancel_requested: false,
          progress: 0,
          error: null,
          stage: "preprocess",
          stage_results: {},
        };
      });
      await fulfillJson(route, currentJobs.find((job) => job.job_id === jobId));
      return;
    }
    const jobDeleteMatch = path.match(/^\/v1\/jobs\/([^/]+)$/);
    if (method === "DELETE" && jobDeleteMatch) {
      currentJobs = currentJobs.filter((job) => job.job_id !== jobDeleteMatch[1]);
      await route.fulfill({ status: 204, body: "" });
      return;
    }
    if (method === "GET" && path === "/v1/jobs/job-active-0001/events") {
      await route.fulfill({ status: 200, contentType: "text/event-stream", body: ": fixture\n\n" });
      return;
    }
    await fulfillJson(route, { detail: `Fixture no definido: ${method} ${path}` }, 404);
  });
}
