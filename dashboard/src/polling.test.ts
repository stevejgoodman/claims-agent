import { POLL_MS, whileRunning } from "./polling";
import type { Run } from "./types";

const run = (status: Run["status"]) => ({ status }) as Run;

describe("whileRunning", () => {
  it.each(["requested", "running"] as const)("polls while %s", (status) => {
    expect(whileRunning(run(status))).toBe(POLL_MS);
  });
  it.each(["finished", "stopped"] as const)("stops when %s", (status) => {
    expect(whileRunning(run(status))).toBe(false);
  });
  it("does not poll with no run", () => {
    expect(whileRunning(null)).toBe(false);
    expect(whileRunning(undefined)).toBe(false);
  });
});
