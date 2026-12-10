import type { DecisionKind, PaymentState, Place, StepKind } from "./types";

export const dollars = (amount: number) =>
  amount.toLocaleString("en-US", { style: "currency", currency: "USD" });

export const percent = (share: number) => `${Math.round(share * 100)}%`;

export function seconds(total: number): string {
  if (total < 60) return `${total.toFixed(1)} s`;
  return `${Math.floor(total / 60)} min ${Math.round(total % 60)} s`;
}

export const when = (time: string | null) =>
  time ? new Date(time).toLocaleString() : "never";

export const PLACES: Record<Place, string> = {
  waiting: "Waiting",
  in_progress: "In progress",
  waiting_for_sign_off: "Waiting for sign-off",
  decided: "Decided",
  left_for_handler: "Left for a handler",
};

export const DECISIONS: Record<DecisionKind, string> = {
  approve: "Approve",
  decline: "Decline",
  refer: "Refer",
};

export const PAYMENTS: Record<PaymentState, string> = {
  pending: "Pending",
  paid: "Paid",
  held: "Held for sign-off",
};

export const STEPS: Record<StepKind, string> = {
  security_check: "Security check",
  tool_call: "Tool call",
  lookup: "Context lookup",
  memory_search: "Memory search",
  memory_save: "Memory save",
  refusal: "Refusal",
  payment_held: "Payment held",
  attempt_failed: "Attempt failed",
};
