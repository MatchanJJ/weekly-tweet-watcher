import { handle } from "./logic.js";

export default {
  fetch: (req, env, ctx) => handle(req, env, ctx),
};
