import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderApp } from "../test/render";
import { DANA } from "../test/fixtures";
import { stubFetch } from "../test/stub";

const unauthorized = { status: 401, body: { detail: "Please sign in again." } };

describe("signing in", () => {
  it("sends a signed-out handler to sign-in", async () => {
    stubFetch({ "GET /api/me": unauthorized });
    renderApp("/");
    expect(
      await screen.findByRole("button", { name: "Sign in" }),
    ).toBeVisible();
  });

  it("signs in and shows the app", async () => {
    const calls = stubFetch({
      "GET /api/me": unauthorized,
      "POST /api/sign-in": DANA,
    });
    renderApp("/sign-in");
    await userEvent.type(await screen.findByLabelText("Email"), DANA.email);
    await userEvent.type(
      screen.getByLabelText("Password"),
      "a long test password",
    );
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText(DANA.name)).toBeVisible();
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({
      email: DANA.email,
      password: "a long test password",
    });
  });

  it("shows the app's message for a wrong password", async () => {
    stubFetch({
      "GET /api/me": unauthorized,
      "POST /api/sign-in": {
        status: 401,
        body: { detail: "Email or password is wrong." },
      },
    });
    renderApp("/sign-in");
    await userEvent.type(await screen.findByLabelText("Email"), "x@y.z");
    await userEvent.type(screen.getByLabelText("Password"), "wrong");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Email or password is wrong.",
    );
  });

  it("signs out and returns to sign-in", async () => {
    stubFetch({
      "GET /api/me": DANA,
      "POST /api/sign-out": { status: 204 },
    });
    renderApp("/");
    await userEvent.click(
      await screen.findByRole("button", { name: "Sign out" }),
    );
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Sign in" })).toBeVisible(),
    );
  });
});
