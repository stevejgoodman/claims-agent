---
type: domain model
title: Claims, Decisions, Attempts, and Payments
description: Defines how claims are worked, recorded, placed in the queue, and paid. Documents decision completeness, cent-precise payout calculations, approval-limit holds, sign-off, retries, and idempotency.
tags: [claims, decisions, payments, attempts, payouts, invariants]
verified:
  - by: openwiki/0.9.0
    at: 2026-12-16T13:02:04.825Z
sources:
  - id: openwiki-source-59467c6f4e571a709c85252e
    resource: repo://docs/INTENT.md
  - id: openwiki-source-d2dbaede6a26ece897033297
    resource: repo://GLOSSARY.md
  - id: openwiki-source-8def3d8dece39d0ebbd369c2
    resource: repo://src/backend/attempts.py
  - id: openwiki-source-43710f8c0664e1c472d1f8e2
    resource: repo://src/backend/calculations.py
  - id: openwiki-source-cba3bffb6e2ef1d0916c05b9
    resource: repo://src/backend/database.py
  - id: openwiki-source-eee138829c083c46978ac251
    resource: repo://src/backend/decisions.py
  - id: openwiki-source-9a3408cc08cb2bf98574d61c
    resource: repo://src/backend/enums.py
  - id: openwiki-source-afb6af61c3bf602656592b83
    resource: repo://src/backend/payout.py
  - id: openwiki-source-6b8b057c1fe9a1fa9040141b
    resource: repo://src/backend/places.py
  - id: openwiki-source-0534bd99d8f7843372ef564d
    resource: repo://src/backend/records.py
  - id: openwiki-source-cee0f33325752c8450b84e89
    resource: repo://src/backend/steps.py
  - id: openwiki-source-595010c988273af486d68eea
    resource: repo://tests/backend/test_handler_actions.py
  - id: openwiki-source-1b39777fa90a316f29e2c8e2
    resource: repo://tests/backend/test_outcomes.py
generated: { by: "openwiki/0.9.0", at: "2026-12-16T13:02:04.825Z" }
---

# Claims, Decisions, Attempts, and Payments

InsureCo’s database is the system of record for claims, policies, customers, attempts, decisions, calculations, and payments. A claim agent works one claim from a clean start, while the application—not the model—owns queue placement, persistence, and payment transitions. The agent reaches the database only through the application; a Gateway may sit in front of the agent’s tool and payment calls.

## Domain relationships

A **claim** belongs to a policy and customer and contains the submitted story, documents, claimed amount, and items. An **attempt** is one run of an agent on that claim. It carries the agent version, trace, model token/cost totals, security-check result, and ordered steps. An attempt can be resumed; it is not synonymous with a dispatch or evaluation run.

A **decision** is the recorded outcome—`approve`, `decline`, or `refer`—and is separate from payment. An approval must point to a **calculation** made during the same attempt. That calculation retains payout lines, a cent-precise total, and whether the approval limit requires sign-off. Only an approval creates the claim’s one **payment**.

```mermaid
stateDiagram-v2
    state "Claim place" as Claim {
        [*] --> Waiting
        Waiting --> InProgress: start attempt
        InProgress --> Waiting: one failure
        InProgress --> Decided: decline or refer
        InProgress --> WaitingForSignOff: approval over limit
        InProgress --> Decided: approval paid
        WaitingForSignOff --> Decided: handler sign-off
        InProgress --> LeftForHandler: two failed attempts
    }
    state "Attempt state" as Attempt {
        [*] --> Unclosed
        Unclosed --> DecidedAttempt: decision settled
        Unclosed --> Failed: non-retryable failure
        Failed --> Unclosed: later dispatch resumes or retries
    }
    state "Payment state" as Payment {
        [*] --> Pending
        Pending --> Paid: amount at or under limit
        Pending --> Held: amount over limit
        Held --> Paid: authorized handler signs off
    }
```

This diagram shows the independently persisted lifecycles; claim place is derived from the attempt, decision, and payment records rather than stored as a claim status. A held payment is the queue’s “waiting for sign-off” place even though its decision is already recorded.

## Claim placement and attempts

The queue consists of set A claims, not evaluation copies, ordered by submission date and claim ID. Dispatch selection takes claims in `waiting` and `in_progress`; a referral is already `decided`, and “left for a handler” means the claim has failed twice. Placement rules are evaluated in priority order: a held payment means `waiting_for_sign_off`; an unclosed attempt means `in_progress`; any decision (including referral) means `decided`; two failed attempts mean `left_for_handler`; one failed attempt remains `in_progress`; and no attempt means `waiting`.

An attempt is `unclosed` while work may continue and closes only as `decided` or `failed`. The database permits at most one unclosed attempt per claim. Starting work resumes that attempt when present; otherwise it opens the next numbered attempt, subject to the claim being workable and not already decided, held, or left for a handler. A stopped run cannot continue its unclosed attempt. A later dispatch can carry on an interrupted attempt, preserving its steps and avoiding a new attempt.

Failures have deliberately different recovery semantics:

- A timeout or rate limit leaves the attempt unclosed so later work continues from its recorded progress.
- Another error closes the attempt as failed; the dispatch may try the claim once more from the start. After two failed attempts, placement is `left_for_handler`.
- One bad claim does not stop the rest of a dispatch.
- Steps are ordered per attempt and keyed by `step_id`; replaying a known step is ignored. The security check is the first kind of step, and its result can refer the claim before the claim agent’s model sees customer content.

## Complete decision records

Every decision request must provide a non-blank plain-language `reason`, the policy wording section relied on, and who or what made the decision. The application adds the decision time and the claims manual version currently in force. These checks implement claims manual section 14 and reject an incomplete record with a 422 that identifies the missing requirement.

An approval must have a payout above zero and a calculation from the current attempt. Its payout must equal the latest calculation’s total exactly; a caller cannot type an unrelated amount. Declines and referrals must have a zero payout and do not get a calculation. Recording a decision does not pay anything. The decision is unique per claim, so a retry or race cannot record a second decision.

The calculation engine applies the policy and plan rules line by line: eligible items are limited, cash is capped, amounts paid by others and applicable deductibles are subtracted, and the benefit maximum is enforced. Negative results become zero. Calculation lines and totals are rounded to US-dollar cents, and the calculation is stored against the attempt that produced it. Its `needs_sign_off` flag is based on the approval limit at calculation time; payment independently checks the current limit when it is attempted.

## Payment and sign-off

An approval creates exactly one payment in `pending`. Payment requires the amount to match the stored payment amount. If the amount is at or below the current approval limit, the payment moves to `paid` and records `paid_at`; the attempt then closes as decided. If it is over the limit, it moves to `held`, the attempt still closes as decided, and the claim remains `waiting_for_sign_off`. The default approval limit is $1,000.00, is a setting handlers can change, and all amounts use US dollars to cent precision.

Only a signed-in handler authorized to sign off over the limit may sign off a held payment. Sign-off changes the held payment directly to `paid` and records both `signed_off_by` and `signed_off_at` (the sign-off time is also `paid_at`). There is no rejection path for held payments in the current product. Evaluation copies cannot be signed off, and an already paid or held payment produces an idempotent “already” result rather than paying again. A payment that is pending or paid is not eligible for sign-off.

The approval-limit boundary is enforced in both the application payment path and, when configured, the Gateway policy: an agent cannot directly pay over the limit. A hold is an expected large-approval path, not a refusal. The handler sign-off is the operation that pays it, without the agent.

## Safety and operational invariants

The following are the important safe-change rules:

1. **No double decision.** `decisions.claim_id` is unique, and recording checks for an existing decision and handles an insertion race as a conflict.
2. **No double payment.** `payments.claim_id` is unique. Payment transitions update only `pending` rows, and sign-off updates only `held` rows; concurrent retries therefore cannot move money twice.
3. **Attempt ownership.** A tool call, payout, decision, or step needs an open attempt. An attempt associated with a stopped or non-running run cannot continue, and a run cannot work a claim outside its own claim set.
4. **Calculation provenance.** An approval’s payout must be the total of a calculation stored for that same attempt; a decision cannot invent or reuse an unlinked total.
5. **Section 14 completeness.** Decision records retain the reason, relied-on section, decision maker, timestamp, and manual version; approvals additionally retain their calculation link and payout.
6. **Approval-limit safety.** Payments over the configured US-dollar limit are held until authorized handler sign-off; changing the limit is handler-controlled and recorded as a setting change.
7. **Cent precision.** Money columns use `Numeric(12, 2)`, calculations round to cents, and approval/payment comparisons use the persisted cent amount.

The focused tests cover derived places and run summaries, sign-off authorization and one-time behavior, evaluation-copy restrictions, limit changes affecting payout calculations, section-14 validation, and idempotent payment/decision behavior. For the broader work lifecycle, see [Claim Run](../workflows/claim-run.md); for handler authentication and sign-off, see [Handler Sign-In and Sign-Off](../workflows/handler-sign-in-and-sign-off.md); and for the record boundary, see [Backend System of Record](../architecture/backend-system-of-record.md).
