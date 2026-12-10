import type { Handler } from "./types";

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, detail: string) {
    super(detail);
    this.status = status;
  }
}

type Listener = () => void;
const unauthorizedListeners = new Set<Listener>();

/** Call `listener` whenever any request is answered with a 401. */
export function onUnauthorized(listener: Listener): () => void {
  unauthorizedListeners.add(listener);
  return () => unauthorizedListeners.delete(listener);
}

async function request<T>(
  method: string,
  path: string,
  body?: unknown,
): Promise<T> {
  const response = await fetch(`/api${path}`, {
    method,
    credentials: "same-origin",
    headers: body === undefined ? {} : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    const answer = await response.json().catch(() => null);
    const detail =
      typeof answer?.detail === "string"
        ? answer.detail
        : `The request failed (${response.status}).`;
    if (response.status === 401) unauthorizedListeners.forEach((l) => l());
    throw new ApiError(response.status, detail);
  }
  return response.status === 204 ? (undefined as T) : response.json();
}

export const getMe = () => request<Handler>("GET", "/me");
export const signIn = (email: string, password: string) =>
  request<Handler>("POST", "/sign-in", { email, password });
export const signOut = () => request<void>("POST", "/sign-out");
