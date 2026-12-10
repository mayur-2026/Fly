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

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const token = localStorage.getItem("fly_token");
  const headers = new Headers(options.headers);
  if (options.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  if (token) headers.set("Authorization", `Bearer ${token}`);

  let response: Response;
  try {
    response = await fetch(path, { ...options, headers });
  } catch {
    throw new ApiError(0, "The API is not reachable. Start the backend and refresh.");
  }

  if (response.status === 204) return undefined as T;
  const body = (await response.json().catch(() => ({}))) as { detail?: unknown } | null;
  if (!response.ok) {
    if (response.status === 401) localStorage.removeItem("fly_token");
    const detail = body && typeof body === "object" ? body.detail : undefined;
    throw new ApiError(response.status, messageFromDetail(detail));
  }
  return body as T;
}
