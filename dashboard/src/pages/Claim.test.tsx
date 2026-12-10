import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import {
  DANA,
  SAM,
  attempt,
  claimPage,
  decided,
  online,
  run,
  step,
} from "../../test/fixtures";
import { renderApp } from "../../test/render";
import { sequence, stubFetch } from "../../test/stub";

const path = "/claims/CLM-1001";
const idle = { "GET /api/runs/current": online() };

describe("the claim page", () => {
  it("says it is loading", () => {
    stubFetch({
      "GET /api/me": DANA,
      ...idle,
      "GET /api/claims/CLM-1001": () => new Promise(() => {}),
    });
    renderApp(path);
    expect(screen.getByRole("status")).toBeVisible();
  });

  it("shows a 404's message", async () => {
    stubFetch({
      "GET /api/me": DANA,
      ...idle,
      "GET /api/claims/CLM-1001": {
        status: 404,
        body: { detail: "No claim CLM-1001." },
      },
    });
    renderApp(path);
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "No claim CLM-1001.",
    );
  });

  it("shows a claim nobody has worked yet", async () => {
    stubFetch({
      "GET /api/me": DANA,
      ...idle,
      "GET /api/claims/CLM-1001": claimPage(),
    });
    renderApp(path);
    expect(await screen.findByText("No decision recorded yet.")).toBeVisible();
    expect(
      screen.getByText("The agent hasn't worked this claim yet."),
    ).toBeVisible();
    expect(screen.getByText("Nothing looked up.")).toBeVisible();
    expect(screen.getByText(/Suitcase \(baggage\): \$450.00/)).toBeVisible();
  });

  it("shows the Decision with its Calculation line by line", async () => {
    stubFetch({
      "GET /api/me": DANA,
      ...idle,
      "GET /api/claims/CLM-1001": claimPage({
        ...decided,
        attempts: [attempt(1)],
      }),
    });
    renderApp(path);
    expect(
      await screen.findByText("The loss is covered. (Relied on: Section 4.2.)"),
    ).toBeVisible();
    expect(screen.getByText("Suitcase, replacement value")).toBeVisible();
    expect(screen.getByText("-$200.00")).toBeVisible();
    expect(screen.getByText(/Claims manual version 3.1/)).toBeVisible();
    expect(
      screen.getByText(/Payment: Held for sign-off, \$1,500.00/),
    ).toBeVisible();
  });

  it("shows who signed off a paid Payment", async () => {
    const payment = {
      ...decided.payment!,
      state: "paid" as const,
      signed_off_by: "Dana Whitfield",
      signed_off_at: "2026-01-06T09:00:00Z",
      paid_at: "2026-01-06T09:00:00Z",
    };
    stubFetch({
      "GET /api/me": DANA,
      ...idle,
      "GET /api/claims/CLM-1001": claimPage({ ...decided, payment }),
    });
    renderApp(path);
    expect(
      await screen.findByText(/signed off by Dana Whitfield/),
    ).toBeVisible();
    expect(screen.queryByRole("button", { name: /Sign off/ })).toBeNull();
  });

  it("lets a handler who can sign off over the limit sign off, then refetches", async () => {
    const paid = { ...decided.payment!, state: "paid" as const };
    const calls = stubFetch({
      "GET /api/me": DANA,
      ...idle,
      "GET /api/claims/CLM-1001": sequence(
        claimPage(decided),
        claimPage({ ...decided, payment: paid }),
      ),
      "POST /api/claims/CLM-1001/sign-off": paid,
    });
    renderApp(path);
    await userEvent.click(
      await screen.findByRole("button", { name: "Sign off $1,500.00" }),
    );
    expect(await screen.findByText(/Payment: Paid/)).toBeVisible();
    expect(calls.filter((c) => c.method === "POST")).toHaveLength(1);
    expect(screen.queryByRole("button", { name: /Sign off/ })).toBeNull();
  });

  it("offers no sign-off to a handler who can't", async () => {
    stubFetch({
      "GET /api/me": SAM,
      ...idle,
      "GET /api/claims/CLM-1001": claimPage(decided),
    });
    renderApp(path);
    await screen.findByText(/Payment: Held/);
    expect(screen.queryByRole("button", { name: /Sign off/ })).toBeNull();
  });

  it("shows a 403 on sign-off as the app wrote it", async () => {
    const detail =
      "Only a handler who can sign off payouts over $1,000.00 can sign off a held payout. Dana can't.";
    stubFetch({
      "GET /api/me": DANA,
      ...idle,
      "GET /api/claims/CLM-1001": claimPage(decided),
      "POST /api/claims/CLM-1001/sign-off": { status: 403, body: { detail } },
    });
    renderApp(path);
    await userEvent.click(
      await screen.findByRole("button", { name: /Sign off/ }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(detail);
  });

  it("opens the latest attempt's steps and collapses earlier attempts", async () => {
    const first = attempt(1, {
      state: "failed",
      error: "Timed out",
      cost: 0.02,
      seconds: 5,
    });
    const second = attempt(2, {
      steps: [
        step(1, { kind: "security_check", line: "Nothing suspicious" }),
        step(2, {
          kind: "lookup",
          line: "Looked up section 4",
          sources: [
            {
              file: "policy-wording.md",
              system: "Policy admin",
              owner: "Product",
              reviewed: "2026-03-01",
            },
          ],
        }),
        step(3, {
          kind: "refusal",
          line: "Payment refused",
          error: "Over the limit",
        }),
        step(4, {
          kind: "payment_held",
          line: "Held for sign-off",
          result: "held",
        }),
      ],
    });
    stubFetch({
      "GET /api/me": DANA,
      ...idle,
      "GET /api/claims/CLM-1001": claimPage({ attempts: [first, second] }),
    });
    renderApp(path);
    const steps = (await screen.findAllByRole("listitem")).filter((li) =>
      li.classList.contains("step"),
    );
    expect(steps).toHaveLength(4);
    expect(steps[2]).toHaveClass("refusal");
    expect(steps[3]).toHaveClass("payment_held");
    expect(steps[0]).not.toHaveClass("refusal");
    expect(within(steps[2]).getByText("Error: Over the limit")).toBeVisible();
    expect(
      within(steps[1]).getByText(/policy-wording.md · Policy admin/),
    ).toBeVisible();
    expect(
      screen.getByText(/Attempt 1: failed \(Timed out\), \$0.02, 5.0 s/),
    ).toBeVisible();
    expect(screen.getByText("trace trace-1")).toBeVisible();
    expect(screen.getByText("trace trace-2")).toBeVisible();
  });

  it("lists each file looked up once, with its source", async () => {
    const source = {
      system: "Policy admin",
      owner: "Product",
      reviewed: "2026-03-01",
    };
    stubFetch({
      "GET /api/me": DANA,
      ...idle,
      "GET /api/claims/CLM-1001": claimPage({
        context_used: [
          {
            file: "policy-wording.md",
            ...source,
            found_by: ["section 4", "definitions"],
          },
          { file: "claims-manual.md", ...source, found_by: ["section 14"] },
        ],
      }),
    });
    renderApp(path);
    expect(await screen.findAllByRole("heading", { level: 3 })).toHaveLength(2);
    expect(screen.getAllByText("policy-wording.md")).toHaveLength(1);
    expect(screen.getByText("definitions")).toBeVisible();
    expect(
      screen.getAllByText(/Policy admin · Product · reviewed 2026-03-01/),
    ).toHaveLength(2);
  });

  it("marks an evaluation copy, links both ways and offers no sign-off", async () => {
    stubFetch({
      "GET /api/me": DANA,
      ...idle,
      "GET /api/claims/CLM-1001-E7": claimPage({
        ...decided,
        claim_id: "CLM-1001-E7",
        source_claim_id: "CLM-1001",
        run_id: 7,
      }),
    });
    renderApp("/claims/CLM-1001-E7");
    expect(
      await screen.findByRole("link", { name: "copy of CLM-1001" }),
    ).toHaveAttribute("href", "/claims/CLM-1001");
    expect(screen.getByRole("link", { name: "evaluation 7" })).toHaveAttribute(
      "href",
      "/evaluations/7",
    );
    expect(screen.queryByRole("button", { name: /Sign off/ })).toBeNull();
  });

  it("polls while the claim is being worked in a running run, and stops after", async () => {
    const calls = stubFetch({
      "GET /api/me": DANA,
      "GET /api/runs/current": online({ run: run({ status: "running" }) }),
      "GET /api/claims/CLM-1001": sequence(
        claimPage({
          place: "in_progress",
          attempts: [attempt(1, { state: "unclosed", ended_at: null })],
        }),
        claimPage({ ...decided, attempts: [attempt(1)] }),
      ),
    });
    renderApp(path);
    await screen.findByText("No decision recorded yet.");
    await waitFor(
      () => expect(screen.getByText(/Payment: Held/)).toBeVisible(),
      { timeout: 4000 },
    );
    const fetched = calls.filter(
      (c) => c.path === "/api/claims/CLM-1001",
    ).length;
    expect(fetched).toBe(2);
  });
});
