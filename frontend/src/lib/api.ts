/** API client. The access token lives in memory only; the refresh token is an httpOnly cookie. */
let accessToken: string | null = null;
let refreshing: Promise<boolean> | null = null;
let onSignedOut: () => void = () => {};

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

export const setToken = (token: string | null) => void (accessToken = token);
export const setSignedOutHandler = (handler: () => void) => void (onSignedOut = handler);

export function refresh(): Promise<boolean> {
  // One refresh at a time, however many requests fail together.
  refreshing ??= fetch("/api/auth/refresh", { method: "POST", headers: { "X-Requested-With": "fetch" } })
    .then(async (r) => {
      accessToken = r.ok ? (await r.json()).access_token : null;
      return r.ok;
    })
    .catch(() => false)
    .finally(() => (refreshing = null));
  return refreshing;
}

async function message(r: Response): Promise<string> {
  try {
    const { detail } = await r.json();
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail) && detail[0]?.msg) return String(detail[0].msg).replace(/^Value error, /, "");
  } catch {
    /* not JSON */
  }
  return r.status === 413 ? "The file is too large" : `The server could not complete this request (${r.status})`;
}

async function send(method: string, path: string, body?: unknown, retry = true): Promise<Response> {
  const headers: Record<string, string> = {};
  if (accessToken) headers.Authorization = `Bearer ${accessToken}`;
  const form = body instanceof FormData;
  if (body !== undefined && !form) headers["Content-Type"] = "application/json";
  let r: Response;
  try {
    r = await fetch(`/api${path}`, { method, headers, body: form ? body : body === undefined ? undefined : JSON.stringify(body) });
  } catch {
    throw new ApiError(0, "Cannot reach the server. Check your connection.");
  }
  if (r.status === 401 && path !== "/auth/login") {
    if (retry && (await refresh())) return send(method, path, body, false);
    accessToken = null;
    onSignedOut();
  }
  if (!r.ok) throw new ApiError(r.status, await message(r));
  return r;
}

const json = async <T>(r: Promise<Response>): Promise<T> => {
  const response = await r;
  return (response.status === 204 ? undefined : await response.json()) as T;
};

export const api = {
  get: <T>(path: string) => json<T>(send("GET", path)),
  post: <T = void>(path: string, body?: unknown) => json<T>(send("POST", path, body)),
  put: <T = void>(path: string, body: unknown) => json<T>(send("PUT", path, body)),
  patch: <T = void>(path: string, body: unknown) => json<T>(send("PATCH", path, body)),
  delete: (path: string) => json<void>(send("DELETE", path)),
};

/** Downloads need the Authorization header, so a plain link would not work. */
export async function download(path: string, fallback: string) {
  const r = await send("GET", path);
  const name = /filename="?([^";]+)"?/.exec(r.headers.get("Content-Disposition") ?? "")?.[1] ?? fallback;
  const url = URL.createObjectURL(await r.blob());
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

export function query(params: Record<string, string | number | string[] | undefined | null>): string {
  const q = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (Array.isArray(value)) value.forEach((v) => q.append(key, v));
    else if (value !== undefined && value !== null && value !== "") q.set(key, String(value));
  }
  return q.size ? `?${q}` : "";
}
