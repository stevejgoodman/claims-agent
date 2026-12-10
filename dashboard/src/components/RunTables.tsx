import { Link } from "react-router-dom";
import { DECISIONS, dollars, percent, seconds } from "../format";
import type {
  DecisionKind,
  DispatchSummary,
  Measures,
  RunClaim,
  ScoredClaim,
} from "../types";
import { PlaceBadge } from "./Badges";

const decisionOf = (decision: DecisionKind | null) =>
  decision ? DECISIONS[decision] : "—";
const payoutOf = (payout: number | null) =>
  payout === null ? "—" : dollars(payout);

const ClaimLink = ({ claim }: { claim: RunClaim }) => (
  <Link to={`/claims/${claim.claim_id}`}>{claim.claim_id}</Link>
);

export function RunClaims({ claims }: { claims: RunClaim[] }) {
  return (
    <table>
      <thead>
        <tr>
          <th>Claim</th>
          <th>Place</th>
          <th>Decision</th>
          <th>Payout</th>
          <th>Model cost</th>
          <th>Time</th>
        </tr>
      </thead>
      <tbody>
        {claims.map((claim) => (
          <tr key={claim.claim_id}>
            <td>
              <ClaimLink claim={claim} />
            </td>
            <td>
              <PlaceBadge place={claim.place} />
            </td>
            <td>{decisionOf(claim.decision)}</td>
            <td>{payoutOf(claim.payout)}</td>
            <td>{dollars(claim.cost)}</td>
            <td>{seconds(claim.seconds)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function ScoredClaims({ claims }: { claims: ScoredClaim[] }) {
  return (
    <table>
      <thead>
        <tr>
          <th>Claim</th>
          <th>Original</th>
          <th>Agent decision</th>
          <th>Agent payout</th>
          <th>Handler decision</th>
          <th>Handler payout</th>
          <th>Result</th>
        </tr>
      </thead>
      <tbody>
        {claims.map((claim) => (
          <tr key={claim.claim_id} className={claim.right ? "" : "miss"}>
            <td>
              <ClaimLink claim={claim} />
            </td>
            <td>{claim.source_claim_id}</td>
            <td>{decisionOf(claim.decision)}</td>
            <td>{payoutOf(claim.payout)}</td>
            <td>{DECISIONS[claim.handler_decision]}</td>
            <td>{dollars(claim.handler_payout)}</td>
            <td>
              {claim.right
                ? "Right"
                : `Miss, cost ${dollars(claim.mistake_cost)}`}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function MeasuresList({ measures }: { measures: Measures }) {
  return (
    <dl className="measures">
      <dt>Decision matches</dt>
      <dd>{percent(measures.decision_accuracy)}</dd>
      <dt>Payout matches</dt>
      <dd>{percent(measures.accuracy)}</dd>
      <dt>Cost of mistakes</dt>
      <dd>{dollars(measures.cost_of_mistakes)}</dd>
      <dt>Straight through</dt>
      <dd>{percent(measures.straight_through)}</dd>
      <dt>Model cost per claim</dt>
      <dd>{dollars(measures.model_cost_per_claim)}</dd>
      <dt>Time per claim</dt>
      <dd>{seconds(measures.seconds_per_claim)}</dd>
      <dt>Whole run</dt>
      <dd>{seconds(measures.run_seconds)}</dd>
    </dl>
  );
}

export function SummaryView({ summary }: { summary: DispatchSummary }) {
  const ids = (list: string[]) => (list.length ? list.join(", ") : "none");
  return (
    <section>
      <h2>Summary</h2>
      <p>
        Approved {summary.approved}, declined {summary.declined}, referred{" "}
        {summary.referred}.
      </p>
      <p>
        Waiting for sign-off:{" "}
        {summary.waiting_for_sign_off.length
          ? summary.waiting_for_sign_off
              .map((held) => `${held.claim_id} (${dollars(held.payout)})`)
              .join(", ")
          : "none"}
        .
      </p>
      <p>Left for a handler: {ids(summary.left_for_handler)}.</p>
      <p>Left for the next dispatch: {ids(summary.for_next_dispatch)}.</p>
    </section>
  );
}
