import type { Run } from "./types";

export const POLL_MS = 2000;

/** How often to refetch a page that shows `run`: every 2 s while it is requested or running, otherwise never. */
export function whileRunning(run: Run | null | undefined): number | false {
  const active = run?.status === "requested" || run?.status === "running";
  return active ? POLL_MS : false;
}
