# Payment is a separate call the harness makes, not part of recording the decision

The claim agent's `record_decision` only records the Decision. For an approval, the app also creates one **pending** Payment for the claim. The harness (code, not the model) then calls `pay_claim` through the route: through the Gateway in Gateway mode, and straight to the app otherwise. The app pays a payment at or under the approval limit, and holds one over it for a handler's sign-off.

This revises the decision in [Which tools and data go behind the Gateway?](https://github.com/stevejgoodman/claims-agent/issues/10) that `record_decision` was the whole act and paid inside the app. INTENT needs the Gateway policy to see and be able to refuse every payment, and it needs a refused payment to wait for sign-off. If the payment were part of `record_decision`, a Gateway refusal would refuse the approval itself. The app would never see it, so there would be nothing left to hold. With a separate call, a refusal leaves a pending Payment for the app to hold, and the Decision still stands.

We rejected two alternatives:
- `record_decision` pays, and the Gateway has no payment rule. The Gateway would never refuse a payment.
- The Gateway refuses an over-limit `record_decision`, and the harness then records the approval directly as held. That uses a bypass of the Gateway to recover from a Gateway refusal.

## Consequences

- The model still has no pay tool. Its work on the claim ends at `record_decision`.
- The harness calls `pay_claim` after every recorded approval, even when the Calculation says it needs sign-off. That way the system's own check is what holds it.
- A Payment moves from **pending** to **paid** or **held**, and from **held** to **paid** on sign-off. There is one Payment per claim, and the app changes its state with conditional updates. Calling `pay_claim` again (on resume or after a restart), or a sign-off racing the harness, can't pay twice.
- A hold shows on the claim as a "payment held" step, not as a refusal.
- Evaluation copies take the same path. Held copies count as finished, and nobody can sign them off.

Decided in [What policies does the Gateway enforce, and how are refusals handled?](https://github.com/stevejgoodman/claims-agent/issues/12).
