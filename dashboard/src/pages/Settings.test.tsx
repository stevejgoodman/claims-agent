import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { DANA, SAM } from "../../test/fixtures";
import { renderApp } from "../../test/render";
import { sequence, stubFetch } from "../../test/stub";
import type { Settings } from "../types";

const before: Settings = {
  approval_limit: 1000,
  changes: [
    { value: 1000, changed_by_name: null, changed_at: "2026-01-01T09:00:00Z" },
  ],
};
const after: Settings = {
  approval_limit: 2500,
  changes: [
    {
      value: 2500,
      changed_by_name: "Dana Whitfield",
      changed_at: "2026-01-06T09:00:00Z",
    },
    ...before.changes,
  ],
};

describe("the settings page", () => {
  it("says it is loading", () => {
    stubFetch({
      "GET /api/me": DANA,
      "GET /api/settings": () => new Promise(() => {}),
    });
    renderApp("/settings");
    expect(screen.getByRole("status")).toBeVisible();
  });

  it("shows an error", async () => {
    stubFetch({
      "GET /api/me": DANA,
      "GET /api/settings": { status: 500, body: { detail: "Broken." } },
    });
    renderApp("/settings");
    expect(await screen.findByRole("alert")).toHaveTextContent("Broken.");
  });

  it("shows the limit and who changed it and when", async () => {
    stubFetch({ "GET /api/me": DANA, "GET /api/settings": after });
    renderApp("/settings");
    expect(await screen.findByText(/Approval limit:/)).toHaveTextContent(
      "$2,500.00",
    );
    expect(
      within(screen.getByRole("table")).getByText("Dana Whitfield"),
    ).toBeVisible();
    expect(screen.getByText("Set when seeded")).toBeVisible();
  });

  it("refuses a value under a cent in the page", async () => {
    stubFetch({ "GET /api/me": DANA, "GET /api/settings": before });
    renderApp("/settings");
    const button = await screen.findByRole("button", { name: "Change limit" });
    expect(button).toBeDisabled();
    await userEvent.type(screen.getByLabelText(/New approval limit/), "0");
    expect(button).toBeDisabled();
  });

  it("changes the limit and shows the new one", async () => {
    const calls = stubFetch({
      "GET /api/me": DANA,
      "GET /api/settings": sequence(before, after),
      "PUT /api/settings/approval-limit": after,
    });
    renderApp("/settings");
    await userEvent.type(
      await screen.findByLabelText(/New approval limit/),
      "2500",
    );
    await userEvent.click(screen.getByRole("button", { name: "Change limit" }));
    expect(await screen.findByText(/Approval limit:/)).toHaveTextContent(
      "$2,500.00",
    );
    expect(calls.find((c) => c.method === "PUT")?.body).toEqual({
      approval_limit: 2500,
    });
    await waitFor(() =>
      expect(screen.getByLabelText(/New approval limit/)).toHaveValue(null),
    );
  });

  it("shows a 403 for a handler who can't sign off over the limit", async () => {
    const detail =
      "Only a handler who can sign off payouts over $1,000.00 can change a setting. Sam Okoye can't.";
    stubFetch({
      "GET /api/me": SAM,
      "GET /api/settings": before,
      "PUT /api/settings/approval-limit": { status: 403, body: { detail } },
    });
    renderApp("/settings");
    await userEvent.type(
      await screen.findByLabelText(/New approval limit/),
      "5000",
    );
    await userEvent.click(screen.getByRole("button", { name: "Change limit" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(detail);
  });
});
