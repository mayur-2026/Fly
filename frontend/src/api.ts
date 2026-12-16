export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

function messageFromDetail(detail: unknown): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((item) => {
        if (!item || typeof item !== "object" || !("msg" in item)) return "Request failed";
        const record = item as { msg: string; loc?: unknown[] };
        const loc = Array.isArray(record.loc) ? record.loc.filter((part) => part !== "body").join(".") : "";
        return loc ? `${loc}: ${record.msg}` : record.msg;
      })
      .join(" ");
  }
  return "Request failed";
}

const GUEST_TOKEN_KEY = "fly_guest_token";

export function getGuestToken(): string {
  let token = localStorage.getItem(GUEST_TOKEN_KEY);
  if (!token) {
    token =
      typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
        ? `gst_${crypto.randomUUID().replace(/-/g, "")}`
        : `gst_${Date.now().toString(36)}${Math.random().toString(36).slice(2, 12)}`;
    localStorage.setItem(GUEST_TOKEN_KEY, token);
  }
  return token;
}

export function setGuestToken(token: string): void {
  localStorage.setItem(GUEST_TOKEN_KEY, token);
}

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const token = localStorage.getItem("fly_token");
  const headers = new Headers(options.headers);
  if (options.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  } else {
    headers.set("X-Guest-Token", getGuestToken());
  }

  let response: Response;
  try {
    response = await fetch(path, { ...options, headers });
  } catch {
    throw new ApiError(0, "The API is not reachable. Start the backend and refresh.");
  }

  const returnedGuest = response.headers.get("X-Guest-Token");
  if (!token && returnedGuest) setGuestToken(returnedGuest);

  if (response.status === 204) return undefined as T;
  const body = (await response.json().catch(() => ({}))) as { detail?: unknown } | null;
  if (!response.ok) {
    if (response.status === 401) localStorage.removeItem("fly_token");
    const detail = body && typeof body === "object" ? body.detail : undefined;
    throw new ApiError(response.status, messageFromDetail(detail));
  }
  return body as T;
}
