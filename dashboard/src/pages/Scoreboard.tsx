import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import * as api from "../api";
import { RouteLabel } from "../components/Badges";
import {
  ClaimAgentsInput,
  DEFAULT_AGENTS,
  validAgents,
} from "../components/ClaimAgents";
import { Empty, ErrorNotice, Loading } from "../components/Notices";
import { dollars, percent, seconds } from "../format";
import {
  canStartRun,
  refreshPages,
  usePollInterval,
  useRunStatus,
} from "../queries";
import type { LabeledSet } from "../types";

const SETS: { value: LabeledSet; label: string }[] = [
  { value: "A", label: "Set A" },
  { value: "B", label: "Set B (held out)" },
  { value: "security", label: "Security set" },
];

function StartEvaluation({ canStart }: { canStart: boolean }) {
  const client = useQueryClient();
  const [labeledSet, setLabeledSet] = useState<LabeledSet>("A");
  const [tiny, setTiny] = useState(true);
  const [agents, setAgents] = useState(DEFAULT_AGENTS);
  const start = useMutation({
    mutationFn: () =>
      api.startEvaluation({
        labeled_set: labeledSet,
        tiny,
        claim_agents: agents,
      }),
    onSettled: () => refreshPages(client),
  });
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        start.mutate();
      }}
    >
      <label>
        Labeled set
        <select
          value={labeledSet}
          onChange={(e) => setLabeledSet(e.target.value as LabeledSet)}
        >
          {SETS.map((set) => (
            <option key={set.value} value={set.value}>
              {set.label}
            </option>
          ))}
        </select>
      </label>
      <label>
        <input
          type="checkbox"
          checked={tiny}
          onChange={(e) => setTiny(e.target.checked)}
        />
        Tiny (five claims)
      </label>
      <ClaimAgentsInput value={agents} onChange={setAgents} />
      <button type="submit" disabled={!canStart || !validAgents(agents)}>
        Start evaluation
      </button>
      {start.error && <ErrorNotice error={start.error} />}
    </form>
  );
}

export function Scoreboard() {
  const status = useRunStatus();
  const evaluations = useQuery({
    queryKey: ["evaluations"],
    queryFn: api.listEvaluations,
    refetchInterval: usePollInterval(),
  });

  if (status.isPending || evaluations.isPending) return <Loading />;
  if (status.error || evaluations.error)
    return <ErrorNotice error={status.error ?? evaluations.error} />;

  return (
    <>
      <h1>Scoreboard</h1>
      <StartEvaluation canStart={canStartRun(status.data)} />
      {evaluations.data.length === 0 ? (
        <Empty>No evaluations yet.</Empty>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Evaluation</th>
              <th>Set</th>
              <th>Status</th>
              <th>Route</th>
              <th>Decision</th>
              <th>Payout</th>
              <th>Cost of mistakes</th>
              <th>Straight through</th>
              <th>Cost per claim</th>
              <th>Time per claim</th>
              <th>Whole run</th>
            </tr>
          </thead>
          <tbody>
            {evaluations.data.map(({ run_id, ...run }) => (
              <tr key={run_id}>
                <td>
                  <Link to={`/evaluations/${run_id}`}>{run_id}</Link>
                </td>
                <td>
                  {run.labeled_set}
                  {run.tiny ? " (tiny)" : ""}
                </td>
                <td>{run.status}</td>
                <td>
                  <RouteLabel route={run.route} />
                </td>
                {run.measures ? (
                  <>
                    <td>{percent(run.measures.decision_accuracy)}</td>
                    <td>{percent(run.measures.accuracy)}</td>
                    <td>{dollars(run.measures.cost_of_mistakes)}</td>
                    <td>{percent(run.measures.straight_through)}</td>
                    <td>{dollars(run.measures.model_cost_per_claim)}</td>
                    <td>{seconds(run.measures.seconds_per_claim)}</td>
                    <td>{seconds(run.measures.run_seconds)}</td>
                  </>
                ) : (
                  <td colSpan={7}>No measures yet</td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}
