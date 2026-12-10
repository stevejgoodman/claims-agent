export type Place =
  | "waiting"
  | "in_progress"
  | "waiting_for_sign_off"
  | "decided"
  | "left_for_handler";
export type DecisionKind = "approve" | "decline" | "refer";
export type PaymentState = "pending" | "paid" | "held";
export type RunKind = "dispatch" | "evaluation";
export type RunStatus = "requested" | "running" | "finished" | "stopped";
export type Route = "gateway" | "direct";
export type LabeledSet = "A" | "B" | "security";
export type AttemptState = "unclosed" | "decided" | "failed";
export type StepKind =
  | "security_check"
  | "tool_call"
  | "lookup"
  | "memory_search"
  | "memory_save"
  | "refusal"
  | "payment_held"
  | "attempt_failed";

export interface Handler {
  handler_id: string;
  name: string;
  email: string;
  role: string;
  can_sign_off_over_limit: boolean;
}

export interface WorkerStatus {
  last_seen_at: string | null;
  route: Route | null;
  online: boolean;
}

export interface HeldPayout {
  claim_id: string;
  payout: number;
}

export interface DispatchSummary {
  approved: number;
  declined: number;
  referred: number;
  waiting_for_sign_off: HeldPayout[];
  left_for_handler: string[];
  for_next_dispatch: string[];
}

export interface Measures {
  decision_accuracy: number;
  accuracy: number;
  cost_of_mistakes: number;
  straight_through: number;
  model_cost_per_claim: number;
  seconds_per_claim: number;
  run_seconds: number;
}

export interface Run {
  run_id: number;
  kind: RunKind;
  status: RunStatus;
  started_by_name: string;
  claim_agents: number;
  route: Route | null;
  requested_at: string;
  started_at: string | null;
  ended_at: string | null;
  labeled_set: LabeledSet | null;
  tiny: boolean | null;
  summary: DispatchSummary | null;
  measures: Measures | null;
}

export interface RunClaim {
  claim_id: string;
  source_claim_id: string | null;
  place: Place;
  decision: DecisionKind | null;
  payout: number | null;
  cost: number;
  seconds: number;
}

export interface ScoredClaim extends RunClaim {
  handler_decision: DecisionKind;
  handler_payout: number;
  right: boolean;
  mistake_cost: number;
}

export interface CurrentRun {
  run: Run | null;
  worker: WorkerStatus;
}

export interface DispatchPage {
  run: Run;
  claims: RunClaim[];
  cost: number;
  seconds: number;
}

export interface EvaluationPage {
  run: Run;
  claims: ScoredClaim[];
  cost: number;
  seconds: number;
}

export interface QueueClaim {
  claim_id: string;
  submitted_on: string;
  claim_type: string;
  amount_claimed: number;
  place: Place;
  decision: DecisionKind | null;
  payout: number | null;
}

export interface SettingChange {
  value: number;
  changed_by_name: string | null;
  changed_at: string;
}

export interface Settings {
  approval_limit: number;
  changes: SettingChange[];
}

export interface CalculationLine {
  description: string;
  amount: number;
}

export interface Decision {
  decision: DecisionKind;
  payout: number;
  calculation: CalculationLine[] | null;
  section: string;
  reason: string;
  decided_by: string;
  decided_at: string;
  manual_version: string;
}

export interface Payment {
  amount: number;
  state: PaymentState;
  signed_off_by: string | null;
  signed_off_at: string | null;
  paid_at: string | null;
}

export interface ClaimItem {
  description: string;
  category: string;
  amount: number;
}

export interface Source {
  file: string;
  system: string;
  owner: string;
  reviewed: string;
}

export interface Step {
  step_id: string;
  attempt_id: number;
  number: number;
  recorded_at: string;
  kind: StepKind;
  line: string;
  sources: Source[];
  result: string | null;
  error: string | null;
}

export interface AttemptPage {
  attempt_id: number;
  claim_id: string;
  run_id: number | null;
  number: number;
  state: AttemptState;
  error: string | null;
  agent_version: string;
  trace_id: string;
  started_at: string;
  ended_at: string | null;
  input_tokens: number;
  output_tokens: number;
  cost: number;
  security_check: string | null;
  seconds: number;
  steps: Step[];
}

export interface ContextFile extends Source {
  found_by: string[];
}

export interface ClaimPage {
  claim_id: string;
  policy_id: string;
  customer_id: string;
  claim_type: string;
  submitted_on: string;
  incident_date: string;
  incident_location: string;
  summary: string;
  story: string;
  items: ClaimItem[];
  amount_claimed: number;
  decision: Decision | null;
  payment: Payment | null;
  place: Place;
  source_claim_id: string | null;
  run_id: number | null;
  attempts: AttemptPage[];
  context_used: ContextFile[];
}

export interface EvaluationStart {
  labeled_set: LabeledSet;
  tiny: boolean;
  claim_agents: number;
}
