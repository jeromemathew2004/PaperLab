import { env } from "@/lib/env";
import type { ErrorEnvelope } from "@/lib/types";

/** A failed API call, carrying the backend's stable error code. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: unknown;

  constructor(status: number, code: string, message: string, details: unknown = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export function apiUrl(path: string): string {
  return `${env.apiUrl}${path}`;
}

export function authHeaders(): Record<string, string> {
  return env.apiKey ? { "X-API-Key": env.apiKey } : {};
}

async function parseError(response: Response): Promise<never> {
  let body: ErrorEnvelope | null = null;
  try {
    body = (await response.json()) as ErrorEnvelope;
  } catch {
    // Not JSON -- a proxy error page or an empty body. Fall through to the
    // generic message below.
  }
  throw new ApiError(
    response.status,
    body?.error.code ?? "unknown_error",
    body?.error.message ?? response.statusText,
    body?.error.details ?? null,
  );
}

/** JSON in, JSON out, with the API key attached and the error envelope
 * translated into an `ApiError`. `body` may be a `FormData` for uploads --
 * `Content-Type` is left for the browser to set in that case, since it has
 * to include the multipart boundary. */
export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const isFormData = init.body instanceof FormData;
  const response = await fetch(apiUrl(path), {
    ...init,
    headers: {
      ...(init.body && !isFormData ? { "Content-Type": "application/json" } : {}),
      ...authHeaders(),
      ...init.headers,
    },
  });
  if (!response.ok) {
    await parseError(response);
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}
