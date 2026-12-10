import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import * as api from "../api";
import { PlaceBadge, RunBanner } from "../components/Badges";
import {
  ClaimAgentsInput,
  DEFAULT_AGENTS,
  validAgents,
} from "../components/ClaimAgents";
import { Empty, ErrorNotice, Loading } from "../components/Notices";
import { DECISIONS, dollars, when } from "../format";
import {
  canStartRun,
  refreshPages,
  usePollInterval,
  useRunStatus,
} from "../queries";
import type { WorkerStatus } from "../types";

const WORKER_COMMAND = "insureco worker";

function WorkerState({ worker }: { worker: WorkerStatus }) {
  if (worker.online)
    return (
      <p className="banner">
        Agent worker online, working through the {worker.route} route.
      </p>
    );
  return (
    <p className="banner offline">
      Agent worker offline. Last seen: {when(worker.last_seen_at)}. Start it
      with <code>{WORKER_COMMAND}</code>.
    </p>
  );
}

function StartDispatch({ canStart }: { canStart: boolean }) {
  const client = useQueryClient();
  const [agents, setAgents] = useState(DEFAULT_AGENTS);
  const start = useMutation({
    mutationFn: () => api.startDispatch(agents),
    onSettled: () => refreshPages(client),
  });
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        start.mutate();
      }}
    >
      <ClaimAgentsInput value={agents} onChange={setAgents} />
      <button type="submit" disabled={!canStart || !validAgents(agents)}>
        Start dispatch
      </button>
      {start.error && <ErrorNotice error={start.error} />}
    </form>
  );
}

export function Queue() {
  const status = useRunStatus();
  const queue = useQuery({
    queryKey: ["queue"],
    queryFn: api.getQueue,
    refetchInterval: usePollInterval(),
  });

  if (status.isPending || queue.isPending) return <Loading />;
  if (status.error || queue.error)
    return <ErrorNotice error={status.error ?? queue.error} />;

  const { run, worker } = status.data;
  return (
    <>
      <h1>Queue</h1>
      <WorkerState worker={worker} />
      {run && <RunBanner run={run} />}
      <StartDispatch canStart={canStartRun(status.data)} />
      {queue.data.length === 0 ? (
        <Empty>No claims in the queue.</Empty>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Claim</th>
              <th>Submitted</th>
              <th>Type</th>
              <th>Claimed</th>
              <th>Place</th>
              <th>Decision</th>
              <th>Payout</th>
            </tr>
          </thead>
          <tbody>
            {queue.data.map((claim) => (
              <tr key={claim.claim_id}>
                <td>
                  <Link to={`/claims/${claim.claim_id}`}>{claim.claim_id}</Link>
                </td>
                <td>{claim.submitted_on}</td>
                <td>{claim.claim_type}</td>
                <td>{dollars(claim.amount_claimed)}</td>
                <td>
                  <PlaceBadge place={claim.place} />
                </td>
                <td>{claim.decision ? DECISIONS[claim.decision] : "—"}</td>
                <td>{claim.payout === null ? "—" : dollars(claim.payout)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}
