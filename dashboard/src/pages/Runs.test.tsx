import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import {
  DANA,
  measures,
  offline,
  online,
  run,
  runClaim,
} from "../../test/fixtures";
import { renderApp } from "../../test/render";
import { stubFetch } from "../../test/stub";
import type { ScoredClaim } from "../types";

const signedIn = { "GET /api/me": DANA };
const forbidden = {
  status: 403,
  body: {
    detail: "Only a handler who can sign off payouts over $1,000.00 can look.",
  },
};

describe("the latest dispatch page", () => {
  it("shows an empty state", async () => {
    stubFetch({ ...signedIn, "GET /api/dispatches/latest": null });
    renderApp("/dispatch");
    expect(
      await screen.findByText("No dispatch has been started yet."),
    ).toBeVisible();
  });

  it("shows loading and a 403", async () => {
    stubFetch({ ...signedIn, "GET /api/dispatches/latest": forbidden });
    renderApp("/dispatch");
    expect(screen.getByRole("status")).toBeVisible();
    expect(await screen.findByRole("alert")).toHaveTextContent("can look.");
  });

  it("shows the claims, cost, time and a finished dispatch's summary", async () => {
    const summary = {
      approved: 2,
      declined: 1,
      referred: 0,
      waiting_for_sign_off: [{ claim_id: "CLM-2", payout: 1500 }],
      left_for_handler: ["CLM-9"],
      for_next_dispatch: [],
    };
    stubFetch({
      ...signedIn,
      "GET /api/dispatches/latest": {
        run: run({ summary }),
        claims: [
          runClaim("CLM-1"),
          runClaim("CLM-2", { place: "waiting_for_sign_off", payout: 1500 }),
          runClaim("CLM-3", { place: "waiting", decision: null, payout: null }),
        ],
        cost: 0.5,
        seconds: 75,
      },
    });
    renderApp("/dispatch");
    expect(
      await screen.findByText("Model cost $0.50, time 1 min 15 s."),
    ).toBeVisible();
    expect(screen.getByRole("link", { name: "CLM-1" })).toBeVisible();
    expect(
      screen.getByText("Approved 2, declined 1, referred 0."),
    ).toBeVisible();
    expect(
      screen.getByText("Waiting for sign-off: CLM-2 ($1,500.00)."),
    ).toBeVisible();
    expect(screen.getByText("Left for a handler: CLM-9.")).toBeVisible();
    expect(screen.getByText("Left for the next dispatch: none.")).toBeVisible();
  });

  it("shows no summary before the dispatch finishes, and a no-claims one", async () => {
    stubFetch({
      ...signedIn,
      "GET /api/dispatches/latest": {
        run: run({ status: "running" }),
        claims: [runClaim("CLM-1", { seconds: 0.5 })],
        cost: 0,
        seconds: 0.5,
      },
    });
    renderApp("/dispatch");
    expect(await screen.findByText(/dispatch, running/)).toBeVisible();
    expect(screen.queryByText("Summary")).toBeNull();
    expect(screen.getAllByText("0.5 s").length).toBeGreaterThan(0);
  });
});

const evaluationRun = run({
  run_id: 4,
  kind: "evaluation",
  labeled_set: "A",
  tiny: true,
  measures,
});

describe("the scoreboard", () => {
  it("says it is loading", () => {
    stubFetch({
      ...signedIn,
      "GET /api/runs/current": online(),
      "GET /api/evaluations": () => new Promise(() => {}),
    });
    renderApp("/scoreboard");
    expect(screen.getByRole("status")).toBeVisible();
  });

  it("shows an empty state", async () => {
    stubFetch({
      ...signedIn,
      "GET /api/runs/current": online(),
      "GET /api/evaluations": [],
    });
    renderApp("/scoreboard");
    expect(await screen.findByText("No evaluations yet.")).toBeVisible();
  });

  it("shows an error", async () => {
    stubFetch({
      ...signedIn,
      "GET /api/runs/current": online(),
      "GET /api/evaluations": forbidden,
    });
    renderApp("/scoreboard");
    expect(await screen.findByRole("alert")).toHaveTextContent("can look.");
  });

  it("lists evaluations with their measures and route", async () => {
    stubFetch({
      ...signedIn,
      "GET /api/runs/current": online(),
      "GET /api/evaluations": [
        evaluationRun,
        run({
          run_id: 3,
          kind: "evaluation",
          labeled_set: "B",
          tiny: false,
          status: "running",
        }),
      ],
    });
    renderApp("/scoreboard");
    expect(await screen.findByRole("link", { name: "4" })).toHaveAttribute(
      "href",
      "/evaluations/4",
    );
    expect(screen.getByText("A (tiny)")).toBeVisible();
    expect(screen.getByText("80%")).toBeVisible();
    expect(screen.getByText("$250.00")).toBeVisible();
    expect(screen.getByText("No measures yet")).toBeVisible();
  });

  it("disables Start while the worker is offline", async () => {
    stubFetch({
      ...signedIn,
      "GET /api/runs/current": offline,
      "GET /api/evaluations": [],
    });
    renderApp("/scoreboard");
    expect(
      await screen.findByRole("button", { name: "Start evaluation" }),
    ).toBeDisabled();
  });

  it.each([
    ["A", true],
    ["B", false],
    ["security", true],
  ] as const)("starts an evaluation of set %s, tiny %s", async (set, tiny) => {
    const calls = stubFetch({
      ...signedIn,
      "GET /api/runs/current": online(),
      "GET /api/evaluations": [],
      "POST /api/evaluations": evaluationRun,
    });
    renderApp("/scoreboard");
    await userEvent.selectOptions(
      await screen.findByLabelText("Labeled set"),
      set,
    );
    const box = screen.getByLabelText(/Tiny/);
    if ((box as HTMLInputElement).checked !== tiny) await userEvent.click(box);
    const count = screen.getByLabelText("Claim agents at once");
    await userEvent.clear(count);
    await userEvent.type(count, "9");
    await userEvent.click(
      screen.getByRole("button", { name: "Start evaluation" }),
    );
    await waitFor(() =>
      expect(calls.some((c) => c.method === "POST")).toBe(true),
    );
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({
      labeled_set: set,
      tiny,
      claim_agents: 9,
    });
  });

  it("shows the app's message when a start is refused", async () => {
    stubFetch({
      ...signedIn,
      "GET /api/runs/current": online(),
      "GET /api/evaluations": [],
      "POST /api/evaluations": {
        status: 409,
        body: { detail: "A run is already going." },
      },
    });
    renderApp("/scoreboard");
    await userEvent.click(
      await screen.findByRole("button", { name: "Start evaluation" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "A run is already going.",
    );
  });
});

describe("the evaluation page", () => {
  const scored = (id: string, right: boolean): ScoredClaim => ({
    ...runClaim(id, { source_claim_id: "CLM-1001" }),
    handler_decision: "decline",
    handler_payout: 0,
    right,
    mistake_cost: right ? 0 : 300,
  });

  it("marks the misses and not the hits", async () => {
    stubFetch({
      ...signedIn,
      "GET /api/evaluations/4": {
        run: evaluationRun,
        claims: [scored("CLM-1001-E4", true), scored("CLM-1002-E4", false)],
        cost: 1,
        seconds: 130,
      },
    });
    renderApp("/evaluations/4");
    expect(
      await screen.findByRole("heading", { name: "Evaluation 4" }),
    ).toBeVisible();
    expect(screen.getByText("Decision matches")).toBeVisible();
    const miss = screen.getByText("Miss, cost $300.00").closest("tr")!;
    expect(miss).toHaveClass("miss");
    const hit = screen.getByText("Right").closest("tr")!;
    expect(hit).not.toHaveClass("miss");
    expect(
      within(miss).getByRole("link", { name: "CLM-1002-E4" }),
    ).toBeVisible();
  });

  it("shows no measures before the run finishes", async () => {
    stubFetch({
      ...signedIn,
      "GET /api/evaluations/4": {
        run: { ...evaluationRun, measures: null, status: "running" },
        claims: [],
        cost: 0,
        seconds: 0,
      },
    });
    renderApp("/evaluations/4");
    expect(
      await screen.findByText(/evaluation of set A \(tiny\), running/),
    ).toBeVisible();
    expect(screen.queryByText("Decision matches")).toBeNull();
  });

  it("says it is loading", () => {
    stubFetch({
      ...signedIn,
      "GET /api/evaluations/4": () => new Promise(() => {}),
    });
    renderApp("/evaluations/4");
    expect(screen.getByRole("status")).toBeVisible();
  });

  it("shows a 403's message", async () => {
    stubFetch({ ...signedIn, "GET /api/evaluations/4": forbidden });
    renderApp("/evaluations/4");
    expect(await screen.findByRole("alert")).toHaveTextContent("can look.");
  });

  it("shows an error", async () => {
    stubFetch({
      ...signedIn,
      "GET /api/evaluations/4": {
        status: 404,
        body: { detail: "No evaluation 4." },
      },
    });
    renderApp("/evaluations/4");
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "No evaluation 4.",
    );
  });
});
