/**
 * Minimal API client for the V.E.C.T.O.R. gateway.
 *
 * The API token arrives once as a URL fragment (#token=...) printed by `vector serve`.
 * It is moved into sessionStorage and the fragment is scrubbed from the address bar.
 */

const TOKEN_KEY = "vector.token";
const TOKEN_PATTERN = /^[A-Za-z0-9_-]{32,}$/;

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
    /** the structured error detail, when the gateway sent one (e.g. a mission's `question`) */
    readonly detail: Record<string, unknown> | null = null,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export function captureTokenFromLocation(loc: Location = window.location): string | null {
  const params = new URLSearchParams(loc.hash.replace(/^#/, ""));
  const token = params.get("token");
  if (token && TOKEN_PATTERN.test(token)) {
    sessionStorage.setItem(TOKEN_KEY, token);
    window.history.replaceState(null, "", loc.pathname + loc.search);
    return token;
  }
  return getToken();
}

export function getToken(): string | null {
  const token = sessionStorage.getItem(TOKEN_KEY);
  return token && TOKEN_PATTERN.test(token) ? token : null;
}

export function clearToken(): void {
  if (sessionStorage.getItem(TOKEN_KEY) === null) return;
  sessionStorage.removeItem(TOKEN_KEY);
  window.dispatchEvent(new Event(TOKEN_LOST));
}

/** Fired when the gateway refused the stored token: the page asks for the link again. */
export const TOKEN_LOST = "vector:token-lost";

/** The token in what the owner pasted: the whole link (cut or not) or the token alone; null when there is none. */
export function parseAccess(pasted: string): string | null {
  const text = pasted.trim();
  const inLink = /(?:^|[#?&])token=([A-Za-z0-9_-]+)/.exec(text)?.[1];
  const token = inLink ?? text;
  return TOKEN_PATTERN.test(token) ? token : null;
}

export type AccessResult = "ok" | "malformed" | "refused" | "unreachable";

/**
 * Connect with a pasted link or token: checked against the gateway first, then kept for this tab only
 * (sessionStorage: it survives a reload and ends with the tab). Never put in a URL, a message or a log.
 */
export async function connectWith(pasted: string): Promise<AccessResult> {
  const token = parseAccess(pasted);
  if (!token) return "malformed";
  let res: Response;
  try {
    res = await fetch("/api/v1/system/status", { headers: { Accept: "application/json", Authorization: `Bearer ${token}` }, credentials: "same-origin" });
  } catch {
    return "unreachable";
  }
  if (res.status === 401 || res.status === 403) return "refused";
  if (!res.ok) return "unreachable";
  sessionStorage.setItem(TOKEN_KEY, token);
  return "ok";
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = getToken();
  const headers = new Headers(init.headers);
  headers.set("Accept", "application/json");
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init.body) headers.set("Content-Type", "application/json");
  // "same-origin", not "omit": a private GitHub Codespaces port sits behind a proxy that
  // authenticates the browser with its own cookie. Without it every API call is stopped at the
  // proxy and never reaches the gateway. The gateway itself still requires the Bearer token and
  // never reads cookies, and same-origin never sends cookies to another site.
  const res = await fetch(`/api/v1${path}`, { ...init, headers, credentials: "same-origin" });
  if (!res.ok) {
    let detail = res.statusText;
    let structured: Record<string, unknown> | null = null;
    try {
      const d = ((await res.json()) as { detail?: string | { message?: string } }).detail;
      if (d && typeof d === "object") structured = d as Record<string, unknown>;
      detail = (typeof d === "string" ? d : d?.message) ?? detail;
    } catch {
      /* non-JSON error body */
    }
    if (res.status === 401) clearToken();
    throw new ApiError(res.status, detail, structured);
  }
  return (await res.json()) as T;
}

export const api = {
  get: <T>(path: string) => request<T>(path),
  post: <T>(path: string, body: unknown, init: RequestInit = {}) =>
    request<T>(path, { ...init, method: "POST", body: JSON.stringify(body) }),
  put: <T>(path: string, body: unknown) =>
    request<T>(path, { method: "PUT", body: JSON.stringify(body) }),
  patch: <T>(path: string, body: unknown) =>
    request<T>(path, { method: "PATCH", body: JSON.stringify(body) }),
  delete: <T>(path: string) => request<T>(path, { method: "DELETE" }),
};

export function openEventStream(onEvent: (raw: string) => void, topic = "*"): () => void {
  const token = getToken();
  if (!token) return () => undefined;
  const scheme = window.location.protocol === "https:" ? "wss" : "ws";
  const url = `${scheme}://${window.location.host}/api/v1/events?topic=${encodeURIComponent(topic)}`;
  let closed = false;
  let socket: WebSocket | null = null;
  let retry = 1000;

  const connect = () => {
    // Token travels as a subprotocol so it never appears in URLs or server logs.
    socket = new WebSocket(url, ["vector.v1", `token.${token}`]);
    socket.onmessage = (msg) => onEvent(String(msg.data));
    socket.onopen = () => {
      retry = 1000;
    };
    socket.onclose = () => {
      if (!closed) {
        setTimeout(connect, retry);
        retry = Math.min(retry * 2, 30000);
      }
    };
  };
  connect();
  return () => {
    closed = true;
    socket?.close();
  };
}
