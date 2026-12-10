import type {
  CurrentRun,
  Handler,
  Measures,
  QueueClaim,
  Run,
  RunClaim,
} from "../src/types";

export const DANA: Handler = {
  handler_id: "HND-01",
  name: "Dana Whitfield",
  email: "dana@insureco.example",
  role: "Senior handler",
  can_sign_off_over_limit: true,
};

export const SAM: Handler = {
  ...DANA,
  handler_id: "HND-02",
  name: "Sam Okoye",
  can_sign_off_over_limit: false,
};

export const claim = (
  id: string,
  over: Partial<QueueClaim> = {},
): QueueClaim => ({
  claim_id: id,
  submitted_on: "2026-01-05",
  claim_type: "Baggage",
  amount_claimed: 450,
  place: "waiting",
  decision: null,
  payout: null,
  ...over,
});

export const run = (over: Partial<Run> = {}): Run => ({
  run_id: 1,
  kind: "dispatch",
  status: "finished",
  started_by_name: DANA.name,
  claim_agents: 3,
  route: "direct",
  requested_at: "2026-01-05T10:00:00Z",
  started_at: "2026-01-05T10:00:05Z",
  ended_at: "2026-01-05T10:05:00Z",
  labeled_set: null,
  tiny: null,
  summary: null,
  measures: null,
  ...over,
});

export const online = (over: Partial<CurrentRun> = {}): CurrentRun => ({
  run: null,
  worker: {
    last_seen_at: "2026-01-05T10:00:00Z",
    route: "direct",
    online: true,
  },
  ...over,
});

export const offline: CurrentRun = {
  run: null,
  worker: { last_seen_at: null, route: null, online: false },
};

export const measures: Measures = {
  decision_accuracy: 0.8,
  accuracy: 0.6,
  cost_of_mistakes: 250,
  straight_through: 0.9,
  model_cost_per_claim: 0.12,
  seconds_per_claim: 42,
  run_seconds: 130,
};

export const runClaim = (
  id: string,
  over: Partial<RunClaim> = {},
): RunClaim => ({
  claim_id: id,
  source_claim_id: null,
  place: "decided",
  decision: "approve",
  payout: 300,
  cost: 0.05,
  seconds: 12,
  ...over,
});
