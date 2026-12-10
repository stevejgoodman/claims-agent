import { PLACES } from "../format";
import type { Place, Route, Run } from "../types";

export const PlaceBadge = ({ place }: { place: Place }) => (
  <span className={`badge place-${place}`}>{PLACES[place]}</span>
);

export const RouteLabel = ({ route }: { route: Route | null }) => (
  <span>{route ?? "no route yet"}</span>
);

export function RunBanner({ run }: { run: Run }) {
  const set =
    run.kind === "evaluation"
      ? ` of set ${run.labeled_set}${run.tiny ? " (tiny)" : ""}`
      : "";
  return (
    <p className={`banner run-${run.status}`}>
      Run {run.run_id}: {run.kind}
      {set}, {run.status}, route <RouteLabel route={run.route} />,{" "}
      {run.claim_agents} claim agents, started by {run.started_by_name}.
    </p>
  );
}
