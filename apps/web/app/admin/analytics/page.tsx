"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { apiFetch } from "../../../lib/api";

interface UserResponse {
  email: string;
  is_admin: boolean;
}

interface AnalyticsSummary {
  registered_users: number;
  active_users: number;
  logins: number;
  separations: number;
  transcriptions: number;
  completed: number;
  failed: number;
  success_rate: number | null;
  average_duration_seconds: number | null;
  audio_minutes: number;
}

interface TimelinePoint {
  date: string;
  logins: number;
  separations: number;
  transcriptions: number;
}

interface RecentLogin {
  occurred_at: string;
  email: string;
  display_name: string | null;
  provider: string;
}

interface RecentOperation {
  id: string;
  created_at: string;
  kind: string;
  state: string;
  project_title: string;
  user_email: string;
  audio_minutes: number | null;
  duration_seconds: number | null;
}

interface AnalyticsResponse {
  generated_at: string;
  period_days: number;
  period_start: string;
  summary: AnalyticsSummary;
  timeline: TimelinePoint[];
  states: Record<string, number>;
  recent_logins: RecentLogin[];
  recent_operations: RecentOperation[];
}

const PERIODS = [7, 30, 90, 365] as const;

function formatNumber(value: number) {
  return new Intl.NumberFormat("en", { maximumFractionDigits: 1 }).format(value);
}

function formatDate(value: string) {
  return new Intl.DateTimeFormat("en", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(value));
}

function formatDuration(seconds: number | null) {
  if (seconds === null) return "—";
  if (seconds < 60) return `${Math.round(seconds)}s`;
  const minutes = Math.floor(seconds / 60);
  const remainder = Math.round(seconds % 60);
  return `${minutes}m ${remainder.toString().padStart(2, "0")}s`;
}

function operationLabel(kind: string) {
  if (kind === "guitar_separation") return "Guitar split";
  return kind.charAt(0).toUpperCase() + kind.slice(1);
}

function MetricCard({ label, value, note }: { label: string; value: string; note: string }) {
  return (
    <article className="analytics-metric">
      <span>{label}</span>
      <strong>{value}</strong>
      <small>{note}</small>
    </article>
  );
}

export default function AdminAnalyticsPage() {
  const router = useRouter();
  const [period, setPeriod] = useState<(typeof PERIODS)[number]>(30);
  const [data, setData] = useState<AnalyticsResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const user = await apiFetch<UserResponse>("/v1/auth/me", {}, true);
      if (!user.is_admin) {
        router.replace("/projects");
        return;
      }
      setData(await apiFetch<AnalyticsResponse>(`/v1/admin/analytics?days=${period}`, {}, true));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load analytics");
    } finally {
      setLoading(false);
    }
  }, [period, router]);

  useEffect(() => {
    load();
  }, [load]);

  const chartMaximum = useMemo(
    () =>
      Math.max(
        1,
        ...(data?.timeline.flatMap((point) => [
          point.logins,
          point.separations,
          point.transcriptions,
        ]) ?? []),
      ),
    [data],
  );
  const stateMaximum = Math.max(1, ...Object.values(data?.states ?? {}));

  return (
    <div className="analytics-page">
      <header className="analytics-header">
        <div>
          <span className="analytics-eyebrow">ADMIN · PRIVATE ACTIVITY</span>
          <h1>Usage analytics</h1>
          <p>Successful sign-ins and real audio operations. Demo seed jobs are excluded.</p>
        </div>
        <div className="analytics-header-actions">
          <Link href="/projects">← Projects</Link>
          <button type="button" onClick={load} disabled={loading}>
            {loading ? "Refreshing…" : "Refresh"}
          </button>
        </div>
      </header>

      <nav className="analytics-periods" aria-label="Analytics period">
        {PERIODS.map((days) => (
          <button
            key={days}
            type="button"
            className={period === days ? "is-active" : ""}
            aria-pressed={period === days}
            onClick={() => setPeriod(days)}
          >
            {days === 365 ? "1 year" : `${days} days`}
          </button>
        ))}
      </nav>

      {error && (
        <div className="analytics-error" role="alert">
          <strong>Analytics unavailable</strong>
          <span>{error}</span>
          <button type="button" onClick={load}>Try again</button>
        </div>
      )}

      {!data && loading && <div className="analytics-loading">Loading private activity…</div>}

      {data && (
        <>
          <section className="analytics-metrics" aria-label="Summary">
            <MetricCard
              label="Sign-ins"
              value={formatNumber(data.summary.logins)}
              note={`${data.summary.active_users} active users`}
            />
            <MetricCard
              label="Separations"
              value={formatNumber(data.summary.separations)}
              note="Full stems + guitar splits"
            />
            <MetricCard
              label="Transcriptions"
              value={formatNumber(data.summary.transcriptions)}
              note={`${formatNumber(data.summary.audio_minutes)} audio min processed`}
            />
            <MetricCard
              label="Success rate"
              value={data.summary.success_rate === null ? "—" : `${data.summary.success_rate}%`}
              note={`${data.summary.completed} completed · ${data.summary.failed} failed`}
            />
            <MetricCard
              label="Average time"
              value={formatDuration(data.summary.average_duration_seconds)}
              note="Completed operations"
            />
            <MetricCard
              label="Accounts"
              value={formatNumber(data.summary.registered_users)}
              note="Registered users"
            />
          </section>

          <section className="analytics-panel analytics-activity-panel">
            <header>
              <div>
                <span>ACTIVITY TREND</span>
                <h2>Daily events</h2>
              </div>
              <div className="analytics-legend" aria-label="Chart legend">
                <span><i className="is-login" /> Sign-ins</span>
                <span><i className="is-separation" /> Separations</span>
                <span><i className="is-transcription" /> Transcriptions</span>
              </div>
            </header>
            <div className="analytics-chart-scroll">
              <div className="analytics-chart" role="img" aria-label="Daily usage bar chart">
                {data.timeline.map((point, index) => (
                  <div
                    className="analytics-chart-day"
                    key={point.date}
                    title={`${point.date}: ${point.logins} sign-ins, ${point.separations} separations, ${point.transcriptions} transcriptions`}
                  >
                    <div className="analytics-chart-bars">
                      <i className="is-login" style={{ height: `${(point.logins / chartMaximum) * 100}%` }} />
                      <i className="is-separation" style={{ height: `${(point.separations / chartMaximum) * 100}%` }} />
                      <i className="is-transcription" style={{ height: `${(point.transcriptions / chartMaximum) * 100}%` }} />
                    </div>
                    {(data.timeline.length <= 31 || index % Math.ceil(data.timeline.length / 12) === 0) && (
                      <time dateTime={point.date}>{point.date.slice(5)}</time>
                    )}
                  </div>
                ))}
              </div>
            </div>
          </section>

          <div className="analytics-split">
            <section className="analytics-panel">
              <header>
                <div><span>HEALTH</span><h2>Operation states</h2></div>
              </header>
              <div className="analytics-states">
                {Object.keys(data.states).length === 0 && <p>No operations in this period.</p>}
                {Object.entries(data.states).map(([state, count]) => (
                  <div key={state}>
                    <span>{state.replaceAll("_", " ")}</span>
                    <i><b style={{ width: `${(count / stateMaximum) * 100}%` }} /></i>
                    <strong>{count}</strong>
                  </div>
                ))}
              </div>
            </section>

            <section className="analytics-panel analytics-login-panel">
              <header>
                <div><span>ACCESS</span><h2>Recent sign-ins</h2></div>
              </header>
              <div className="analytics-list">
                {data.recent_logins.length === 0 && <p>No sign-ins in this period.</p>}
                {data.recent_logins.map((login, index) => (
                  <article key={`${login.occurred_at}-${login.email}-${index}`}>
                    <i aria-hidden="true">{(login.display_name || login.email).charAt(0).toUpperCase()}</i>
                    <span><strong>{login.display_name || login.email}</strong><small>{login.email}</small></span>
                    <time dateTime={login.occurred_at}>{formatDate(login.occurred_at)}</time>
                  </article>
                ))}
              </div>
            </section>
          </div>

          <section className="analytics-panel analytics-operations-panel">
            <header>
              <div><span>PROCESSING</span><h2>Recent operations</h2></div>
              <small>Last updated {formatDate(data.generated_at)}</small>
            </header>
            <div className="analytics-table-scroll">
              <table>
                <thead>
                  <tr><th>Started</th><th>Operation</th><th>Project</th><th>User</th><th>Audio</th><th>Duration</th><th>Status</th></tr>
                </thead>
                <tbody>
                  {data.recent_operations.map((operation) => (
                    <tr key={operation.id}>
                      <td data-label="Started"><time dateTime={operation.created_at}>{formatDate(operation.created_at)}</time></td>
                      <td data-label="Operation">{operationLabel(operation.kind)}</td>
                      <td data-label="Project"><strong>{operation.project_title}</strong></td>
                      <td data-label="User">{operation.user_email}</td>
                      <td data-label="Audio">{operation.audio_minutes === null ? "—" : `${operation.audio_minutes} min`}</td>
                      <td data-label="Duration">{formatDuration(operation.duration_seconds)}</td>
                      <td data-label="Status"><span className={`analytics-status is-${operation.state}`}>{operation.state.replaceAll("_", " ")}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {data.recent_operations.length === 0 && <p className="analytics-empty">No operations in this period.</p>}
            </div>
          </section>
        </>
      )}
    </div>
  );
}
