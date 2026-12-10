import { DECISIONS, PAYMENTS, dollars, when } from "../format";
import type { Decision, Payment } from "../types";

export function DecisionPanel({
  decision,
  payment,
}: {
  decision: Decision | null;
  payment: Payment | null;
}) {
  if (!decision)
    return (
      <section>
        <h2>Decision</h2>
        <p className="empty">No decision recorded yet.</p>
      </section>
    );
  return (
    <section>
      <h2>Decision</h2>
      <p>
        <strong>{DECISIONS[decision.decision]}</strong>, payout{" "}
        {dollars(decision.payout)}
      </p>
      <p>
        {decision.reason} (Relied on: {decision.section}.)
      </p>
      <p>
        By {decision.decided_by} at {when(decision.decided_at)}. Claims manual
        version {decision.manual_version}.
      </p>
      {decision.calculation && (
        <table>
          <caption>Calculation</caption>
          <tbody>
            {decision.calculation.map((line, index) => (
              <tr key={index}>
                <td>{line.description}</td>
                <td>{dollars(line.amount)}</td>
              </tr>
            ))}
            <tr>
              <th>Total</th>
              <th>{dollars(decision.payout)}</th>
            </tr>
          </tbody>
        </table>
      )}
      {payment && (
        <p>
          Payment: {PAYMENTS[payment.state]}, {dollars(payment.amount)}
          {payment.signed_off_by &&
            `, signed off by ${payment.signed_off_by} at ${when(payment.signed_off_at)}`}
          {payment.paid_at && `, paid ${when(payment.paid_at)}`}.
        </p>
      )}
    </section>
  );
}
