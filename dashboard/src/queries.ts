import { useQuery, type QueryClient } from "@tanstack/react-query";
import * as api from "./api";
import { whileRunning } from "./polling";
import type { CurrentRun } from "./types";

const RUN_STATUS = ["run-status"];

/** The latest run and the worker's state, refetched every 2 s while the run is requested or running. */
export function useRunStatus() {
  return useQuery({
    queryKey: RUN_STATUS,
    queryFn: api.getRunStatus,
    refetchInterval: (query) => whileRunning(query.state.data?.run),
  });
}

/** How often a page that shows a run's work should refetch it. */
export const usePollInterval = () => whileRunning(useRunStatus().data?.run);

/** Whether a run may be started: the worker is online and no run is requested or running. */
export function canStartRun(status: CurrentRun): boolean {
  return status.worker.online && whileRunning(status.run) === false;
}

/** Refetch every page's data except who is signed in, after a run is started or a claim changes. */
export const refreshPages = (client: QueryClient) =>
  client.invalidateQueries({ predicate: (q) => q.queryKey[0] !== "me" });
