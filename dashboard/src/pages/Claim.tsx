import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "react-router-dom";
import * as api from "../api";
import { PlaceBadge } from "../components/Badges";
import { ErrorNotice, Loading } from "../components/Notices";
import { AttemptLine, AttemptList } from "../claim/AttemptList";
import { ContextUsed } from "../claim/ContextUsed";
import { DecisionPanel } from "../claim/DecisionPanel";
import { SignOff } from "../claim/SignOff";
import { StepList } from "../claim/StepList";
import { dollars } from "../format";
import { usePollInterval } from "../queries";
import { useSession } from "../session";
import type { ClaimPage } from "../types";

const beingWorked = (claim?: ClaimPage) =>
  claim?.place === "waiting" ||
  claim?.place === "in_progress" ||
  claim?.attempts.some((attempt) => attempt.state === "unclosed");

export function Claim() {
  const id = useParams().id ?? "";
  const { handler } = useSession();
  const runPolling = usePollInterval();
  const claim = useQuery({
    queryKey: ["claim", id],
    queryFn: () => api.getClaim(id),
    refetchInterval: (query) =>
      beingWorked(query.state.data) ? runPolling : false,
  });

  if (claim.isPending) return <Loading />;
  if (claim.error) return <ErrorNotice error={claim.error} />;

  const page = claim.data;
  const latest = page.attempts.at(-1);
  const earlier = page.attempts.slice(0, -1).reverse();
  const canSignOff =
    page.payment?.state === "held" &&
    page.source_claim_id === null &&
    handler?.can_sign_off_over_limit;

  return (
    <>
      <h1>
        {page.claim_id} <PlaceBadge place={page.place} />
      </h1>
      {page.source_claim_id && (
        <p className="banner">
          Evaluation copy:{" "}
          <Link to={`/claims/${page.source_claim_id}`}>
            copy of {page.source_claim_id}
          </Link>
          {page.run_id !== null && (
            <>
              , worked in{" "}
              <Link to={`/evaluations/${page.run_id}`}>
                evaluation {page.run_id}
              </Link>
            </>
          )}
          .
        </p>
      )}
      <section>
        <h2>Details</h2>
        <p>
          {page.claim_type}, claimed {dollars(page.amount_claimed)}. Policy{" "}
          {page.policy_id}, customer {page.customer_id}. Submitted{" "}
          {page.submitted_on}, incident {page.incident_date} at{" "}
          {page.incident_location}.
        </p>
        <p>{page.summary}</p>
        <ul>
          {page.items.map((item, index) => (
            <li key={index}>
              {item.description} ({item.category}): {dollars(item.amount)}
            </li>
          ))}
        </ul>
      </section>
      <DecisionPanel decision={page.decision} payment={page.payment} />
      {canSignOff && page.payment && (
        <SignOff claimId={page.claim_id} amount={page.payment.amount} />
      )}
      <section>
        <h2>What the agent did</h2>
        {latest ? (
          <>
            <p>
              <AttemptLine attempt={latest} />
            </p>
            <StepList steps={latest.steps} />
          </>
        ) : (
          <p className="empty">The agent hasn't worked this claim yet.</p>
        )}
        {earlier.length > 0 && (
          <>
            <h3>Earlier attempts</h3>
            <AttemptList attempts={earlier} />
          </>
        )}
      </section>
      <ContextUsed files={page.context_used} />
    </>
  );
}
