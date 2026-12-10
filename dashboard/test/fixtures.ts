import type {
  AttemptPage,
  ClaimPage,
  CurrentRun,
  Handler,
  Measures,
  QueueClaim,
  Run,
  RunClaim,
  Step,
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

export const step = (number: number, over: Partial<Step> = {}): Step => ({
  step_id: `s${number}`,
  attempt_id: 1,
  number,
  recorded_at: "2026-01-05T10:00:10Z",
  kind: "tool_call",
  line: `Step ${number} happened`,
  sources: [],
  result: null,
  error: null,
  ...over,
});

export const attempt = (
  number: number,
  over: Partial<AttemptPage> = {},
): AttemptPage => ({
  attempt_id: number,
  claim_id: "CLM-1001",
  run_id: null,
  number,
  state: "decided",
  error: null,
  agent_version: "v1",
  trace_id: `trace-${number}`,
  started_at: "2026-01-05T10:00:00Z",
  ended_at: "2026-01-05T10:01:00Z",
  input_tokens: 100,
  output_tokens: 50,
  cost: 0.04,
  security_check: null,
  seconds: 60,
  steps: [],
  ...over,
});

export const claimPage = (over: Partial<ClaimPage> = {}): ClaimPage => ({
  claim_id: "CLM-1001",
  policy_id: "POL-1",
  customer_id: "CUS-1",
  claim_type: "Baggage",
  submitted_on: "2026-01-05",
  incident_date: "2026-01-01",
  incident_location: "Lisbon",
  summary: "Lost suitcase",
  story: "It went missing.",
  items: [{ description: "Suitcase", category: "baggage", amount: 450 }],
  amount_claimed: 450,
  decision: null,
  payment: null,
  place: "waiting",
  source_claim_id: null,
  run_id: null,
  attempts: [],
  context_used: [],
  ...over,
});

export const decided: Partial<ClaimPage> = {
  place: "waiting_for_sign_off",
  decision: {
    decision: "approve",
    payout: 1500,
    calculation: [
      { description: "Suitcase, replacement value", amount: 1700 },
      { description: "Less the excess", amount: -200 },
    ],
    section: "Section 4.2",
    reason: "The loss is covered.",
    decided_by: "InsureCo Agent v1",
    decided_at: "2026-01-05T10:01:00Z",
    manual_version: "3.1",
  },
  payment: {
    amount: 1500,
    state: "held",
    signed_off_by: null,
    signed_off_at: null,
    paid_at: null,
  },
};
