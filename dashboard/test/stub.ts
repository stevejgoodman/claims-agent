import { vi } from "vitest";

type Answer = unknown;
export type Routes = Record<string, Answer | Answer[]>;

class Sequence {
  constructor(readonly answers: unknown[]) {}
}

/** Answer a route with each of `answers` in turn, the last one repeating. */
export const sequence = (...answers: unknown[]) => new Sequence(answers);

export interface Call {
  method: string;
  path: string;
  body: unknown;
}

/** Stand in for `fetch`: each "METHOD /api/path" key answers with a body, a status and body, or a `sequence` of them. */
export function stubFetch(routes: Routes) {
  const calls: Call[] = [];
  const turns: Record<string, number> = {};
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit = {}) => {
      const method = init.method ?? "GET";
      const key = `${method} ${url}`;
      calls.push({
        method,
        path: url,
        body: init.body ? JSON.parse(init.body as string) : undefined,
      });
      const entry = routes[key];
      if (entry === undefined)
        return Response.json({ detail: `No stub for ${key}` }, { status: 500 });
      const list = entry instanceof Sequence ? entry.answers : [entry];
      const turn = Math.min(turns[key] ?? 0, list.length - 1);
      turns[key] = (turns[key] ?? 0) + 1;
      const answer = list[turn];
      const resolved = typeof answer === "function" ? answer() : answer;
      const { status = 200, body } = (
        resolved && typeof resolved === "object" && "body" in resolved
          ? resolved
          : { body: resolved }
      ) as { status?: number; body?: unknown };
      if (status === 204) return new Response(null, { status });
      return Response.json(body, { status });
    }),
  );
  return calls;
}
