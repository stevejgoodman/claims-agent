import { act, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, vi } from "vitest";
import { DANA, claim, offline, online, run } from "../../test/fixtures";
import { renderApp } from "../../test/render";
import { sequence, stubFetch } from "../../test/stub";
import { POLL_MS } from "../polling";

const signedIn = { "GET /api/me": DANA };

afterEach(() => vi.useRealTimers());

describe("the queue page", () => {
  it("says it is loading", () => {
    stubFetch({ ...signedIn, "GET /api/queue": () => new Promise(() => {}) });
    renderApp("/");
    expect(screen.getByRole("status")).toBeVisible();
  });

  it("says when the queue is empty", async () => {
    stubFetch({
      ...signedIn,
      "GET /api/queue": [],
      "GET /api/runs/current": online(),
    });
    renderApp("/");
    expect(await screen.findByText("No claims in the queue.")).toBeVisible();
  });

  it("shows each claim with its place", async () => {
    stubFetch({
      ...signedIn,
      "GET /api/queue": [
        claim("CLM-1", {
          place: "waiting_for_sign_off",
          decision: "approve",
          payout: 1500,
        }),
        claim("CLM-2", { place: "left_for_handler" }),
        claim("CLM-3"),
        claim("CLM-4", { place: "in_progress" }),
        claim("CLM-5", { place: "decided", decision: "decline", payout: 0 }),
      ],
      "GET /api/runs/current": online(),
    });
    renderApp("/");
    expect(await screen.findByText("Waiting for sign-off")).toBeVisible();
    expect(screen.getByText("Left for a handler")).toBeVisible();
    expect(screen.getByText("Waiting")).toBeVisible();
    expect(screen.getByText("In progress")).toBeVisible();
    expect(screen.getByText("Decided")).toBeVisible();
    expect(screen.getByText("$1,500.00")).toBeVisible();
    expect(screen.getByRole("link", { name: "CLM-1" })).toHaveAttribute(
      "href",
      "/claims/CLM-1",
    );
  });

  it("shows an error", async () => {
    stubFetch({
      ...signedIn,
      "GET /api/queue": { status: 500, body: { detail: "Broken." } },
      "GET /api/runs/current": online(),
    });
    renderApp("/");
    expect(await screen.findByRole("alert")).toHaveTextContent("Broken.");
  });

  it("shows a 403's message as the app wrote it", async () => {
    const detail =
      "Only a handler who can sign off payouts over $1,000.00 can look. Sam can't.";
    stubFetch({
      ...signedIn,
      "GET /api/queue": { status: 403, body: { detail } },
      "GET /api/runs/current": online(),
    });
    renderApp("/");
    expect(await screen.findByRole("alert")).toHaveTextContent(detail);
  });

  it("sends the handler to sign-in when a call is answered with a 401", async () => {
    stubFetch({
      ...signedIn,
      "GET /api/queue": {
        status: 401,
        body: { detail: "Please sign in again." },
      },
      "GET /api/runs/current": online(),
    });
    renderApp("/");
    expect(
      await screen.findByRole("button", { name: "Sign in" }),
    ).toBeVisible();
  });

  it("shows the offline worker, how to start it and a disabled Start", async () => {
    stubFetch({
      ...signedIn,
      "GET /api/queue": [],
      "GET /api/runs/current": offline,
    });
    renderApp("/");
    expect(await screen.findByText(/Agent worker offline/)).toHaveTextContent(
      "Last seen: never",
    );
    expect(screen.getByText("insureco worker")).toBeVisible();
    expect(
      screen.getByRole("button", { name: "Start dispatch" }),
    ).toBeDisabled();
  });

  it.each(["gateway", "direct"] as const)(
    "shows the %s route when the worker is online",
    async (route) => {
      stubFetch({
        ...signedIn,
        "GET /api/queue": [],
        "GET /api/runs/current": online({
          worker: { last_seen_at: "2026-01-05T10:00:00Z", route, online: true },
        }),
      });
      renderApp("/");
      expect(
        await screen.findByText(
          `Agent worker online, working through the ${route} route.`,
        ),
      ).toBeVisible();
      expect(
        screen.getByRole("button", { name: "Start dispatch" }),
      ).toBeEnabled();
    },
  );

  it.each(["requested", "running", "finished", "stopped"] as const)(
    "shows a %s run",
    async (status) => {
      stubFetch({
        ...signedIn,
        "GET /api/queue": [],
        "GET /api/runs/current": online({
          run: run({ status, route: status === "requested" ? null : "direct" }),
        }),
      });
      renderApp("/");
      expect(
        await screen.findByText(new RegExp(`dispatch, ${status}`)),
      ).toBeVisible();
    },
  );

  it("sends the chosen count and refuses 0 and 26", async () => {
    const calls = stubFetch({
      ...signedIn,
      "GET /api/queue": [],
      "GET /api/runs/current": online(),
      "POST /api/dispatches": run({ status: "requested" }),
    });
    renderApp("/");
    const count = await screen.findByLabelText("Claim agents at once");
    const start = screen.getByRole("button", { name: "Start dispatch" });
    for (const bad of ["0", "26"]) {
      await userEvent.clear(count);
      await userEvent.type(count, bad);
      expect(start).toBeDisabled();
    }
    await userEvent.clear(count);
    await userEvent.type(count, "7");
    await userEvent.click(start);
    await waitFor(() =>
      expect(calls.some((c) => c.method === "POST")).toBe(true),
    );
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({
      claim_agents: 7,
    });
  });

  it("shows the app's message when a start is refused", async () => {
    stubFetch({
      ...signedIn,
      "GET /api/queue": [],
      "GET /api/runs/current": online(),
      "POST /api/dispatches": {
        status: 409,
        body: { detail: "A run is already going." },
      },
    });
    renderApp("/");
    await userEvent.click(
      await screen.findByRole("button", { name: "Start dispatch" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "A run is already going.",
    );
  });

  it("disables Start while a run is going", async () => {
    stubFetch({
      ...signedIn,
      "GET /api/queue": [],
      "GET /api/runs/current": online({ run: run({ status: "running" }) }),
    });
    renderApp("/");
    expect(
      await screen.findByRole("button", { name: "Start dispatch" }),
    ).toBeDisabled();
  });

  it("polls every 2 s while a run is going, and stops when it finishes", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const calls = stubFetch({
      ...signedIn,
      "GET /api/queue": [],
      "GET /api/runs/current": sequence(
        online({ run: run({ status: "running" }) }),
        online({ run: run({ status: "finished" }) }),
      ),
    });
    renderApp("/");
    await screen.findByText(/dispatch, running/);
    const polls = () =>
      calls.filter((c) => c.path === "/api/runs/current").length;
    await act(() => vi.advanceTimersByTimeAsync(POLL_MS + 100));
    await screen.findByText(/dispatch, finished/);
    const settled = polls();
    expect(settled).toBe(2);
    await act(() => vi.advanceTimersByTimeAsync(POLL_MS * 3));
    expect(polls()).toBe(settled);
  });
});
