import type { Handler } from "../src/types";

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
