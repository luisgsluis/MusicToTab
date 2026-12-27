export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
export const AUTH_DISABLED = process.env.NEXT_PUBLIC_AUTH_DISABLED === "true";
let cachedCsrfToken: string | null = null;

export class AuthenticationExpiredError extends Error {
  constructor() {
    super("Your session has expired. Please sign in again.");
    this.name = "AuthenticationExpiredError";
  }
}

export function handleAuthenticationFailure(response: Response, authenticated: boolean): void {
  if (!authenticated || response.status !== 401) return;
  cachedCsrfToken = null;
  if (!AUTH_DISABLED && typeof window !== "undefined" && window.location.pathname !== "/login") {
    window.location.replace("/login");
  }
  throw new AuthenticationExpiredError();
}

function getCookie(name: string): string | null {
  if (typeof window === "undefined") return null;
  const prefix = `${encodeURIComponent(name)}=`;
  const value = document.cookie.split("; ").find((item) => item.startsWith(prefix));
  return value ? decodeURIComponent(value.slice(prefix.length)) : null;
}

export async function apiFetch<T>(
  path: string,
  options: RequestInit = {},
  _authenticated = false,
): Promise<T> {
  const headers = new Headers(options.headers);
  headers.set("Content-Type", "application/json");
  const method = (options.method ?? "GET").toUpperCase();
  if (_authenticated && !["GET", "HEAD", "OPTIONS"].includes(method)) {
    let csrf = getCookie("mtt_csrf") || cachedCsrfToken;
    if (!csrf) {
      const csrfResponse = await fetch(`${API_URL}/v1/auth/csrf`, {
        credentials: "include",
      });
      handleAuthenticationFailure(csrfResponse, _authenticated);
      if (!csrfResponse.ok) throw new Error("Could not initialize the secure session");
      const csrfBody = (await csrfResponse.json()) as { token: string };
      csrf = csrfBody.token;
      cachedCsrfToken = csrf;
    }
    if (csrf) headers.set("X-CSRF-Token", csrf);
  }
  const response = await fetch(`${API_URL}${path}`, {
    ...options,
    headers,
    credentials: "include",
  });
  if (path === "/v1/auth/google" || path === "/v1/auth/login" || path === "/v1/auth/logout") {
    cachedCsrfToken = null;
  }
  handleAuthenticationFailure(response, _authenticated);
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = await response.json();
      if (typeof body.detail === "string") detail = body.detail;
      if (
        body.detail &&
        typeof body.detail === "object" &&
        typeof body.detail.message === "string"
      ) {
        detail = body.detail.message;
      }
    } catch {
      // cuerpo no JSON
    }
    throw new Error(detail);
  }
  if (response.status === 204 || response.headers.get("content-length") === "0") {
    return undefined as T;
  }
  const text = await response.text();
  return (text ? JSON.parse(text) : undefined) as T;
}
