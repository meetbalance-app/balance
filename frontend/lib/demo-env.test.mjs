/**
 * The demo frontend starts with nothing of the operator's but how to run (#1636).
 *
 * The unit filled the operator's frontend environment from `backend/.env`, so everything in that
 * file was in `process.env` (it loads `backend/.env.frontend` now, #1765). The demo frontend serves
 * every visitor of the public demo; it used to start with all of it.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { DEMO_FRONTEND_KEEPS, demoFrontendEnv } from "./demo-env.mjs";

const OPERATOR = {
  PATH: "/usr/bin:/bin",
  HOME: "/opt/balance",
  NODE_ENV: "production",
  EXPOSE_HOST: "0.0.0.0",
  TRUSTED_PROXY_IPS: "127.0.0.1,::1",
  SECRET_KEY: "operator-secret-key-not-for-the-demo",
  API_TOKEN: "operator-machine-token",
  ENABLE_BANKING_APP_ID: "operator-app-id",
  ASSISTANT_API_KEY_ANTHROPIC: "operator-assistant-key",
  DATABASE_URL: "sqlite+aiosqlite:///data/balance.db",
  DEMO_INSTANCE: "true",
};

describe("the demo frontend's environment", () => {
  it("carries no secret and no setting of the operator's", () => {
    const env = demoFrontendEnv(OPERATOR, "demo-token");
    for (const name of [
      "SECRET_KEY",
      "ENABLE_BANKING_APP_ID",
      "ASSISTANT_API_KEY_ANTHROPIC",
      "DATABASE_URL",
      "DEMO_INSTANCE",
    ]) {
      expect(env).not.toHaveProperty(name);
    }
    expect(Object.values(env)).not.toContain(OPERATOR.SECRET_KEY);
    expect(Object.values(env)).not.toContain(OPERATOR.API_TOKEN);
  });

  it("keeps how to run and where to bind, and the demo's own values", () => {
    const env = demoFrontendEnv(OPERATOR, "demo-token");
    expect(env).toMatchObject({
      PATH: OPERATOR.PATH,
      HOME: OPERATOR.HOME,
      NODE_ENV: "production",
      EXPOSE_HOST: "0.0.0.0",
      TRUSTED_PROXY_IPS: OPERATOR.TRUSTED_PROXY_IPS,
      BALANCE_DEMO_SUBPROCESS: "true",
      API_TOKEN: "demo-token",
      DASHBOARD_PORT: "3001",
      BACKEND_URL: "http://localhost:8100",
      RENDER_SELF_ORIGIN: "http://127.0.0.1:3001",
    });
  });

  it("names the American household's backend beside the Dutch one (#1822)", () => {
    // The ports `main.DEMO_BACKENDS` starts the two demo backends on.
    const env = demoFrontendEnv(OPERATOR, "demo-token");
    expect(env.BACKEND_URL).toBe("http://localhost:8100");
    expect(env.BACKEND_URL_US).toBe("http://localhost:8101");
  });

  it("reads the trusted proxies from the operator frontend's own file (#1765)", () => {
    const env = demoFrontendEnv(
      { ...OPERATOR, BALANCE_FRONTEND_ENV_FILE: "/opt/balance/backend/.env.frontend" },
      "demo-token",
    );
    expect(env.BALANCE_FRONTEND_ENV_FILE).toBe("/opt/balance/backend/.env.frontend");
  });

  it("answers HTTPS with the dashboard's certificate, as a browser keeps the box's name to HTTPS on every port (#1764)", () => {
    const tls = {
      TLS_CERT_FILE: "/etc/balance/tls/server.crt",
      TLS_KEY_FILE: "/etc/balance/tls/server.key",
      TLS_CA_FILE: "/etc/balance/tls/ca.crt",
    };
    expect(demoFrontendEnv({ ...OPERATOR, ...tls }, "demo-token")).toMatchObject(tls);
    // Local TLS off: nothing to keep, and the demo serves plain HTTP like the operator's frontend.
    expect(demoFrontendEnv(OPERATOR, "demo-token")).not.toHaveProperty("TLS_CERT_FILE");
  });

  it("names every kept key only once and adds none the operator lacks", () => {
    expect(new Set(DEMO_FRONTEND_KEEPS).size).toBe(DEMO_FRONTEND_KEEPS.length);
    const env = demoFrontendEnv({ PATH: "/bin" }, "");
    expect(env).not.toHaveProperty("HOME");
    expect(env.API_TOKEN).toBe("");
  });

  it("is what server.mjs hands the demo frontend", () => {
    // The spread of the whole environment was the leak; the helper is the only way in now.
    const server = readFileSync(join(process.cwd(), "server.mjs"), "utf8");
    expect(server).toContain("demoFrontendEnv(process.env, demoToken)");
    expect(server).not.toContain("...process.env");
  });
});
