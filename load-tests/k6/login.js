import { randomBytes } from "k6/crypto";
import encoding from "k6/encoding";
import http from "k6/http";
import { check, sleep } from "k6";
import { Trend } from "k6/metrics";
import exec from "k6/execution";

const BASE = __ENV.BASE_URL || "http://localhost:3000/api";
const LOGINS = Number(__ENV.LOGINS || 200);
const VUS = Number(__ENV.VUS || 100);
const ACCOUNTS = Number(__ENV.ACCOUNTS || 20);
const health = new Trend("health_during_load", true);

export const options = {
  setupTimeout: "10m",
  discardResponseBodies: true,
  scenarios: {
    logins: { executor: "shared-iterations", vus: VUS, iterations: LOGINS, maxDuration: "10m", exec: "login" },
    probe: { executor: "constant-arrival-rate", rate: 2, timeUnit: "1s", duration: __ENV.PROBE || "20s", preAllocatedVUs: 20, exec: "probe" },
  },
};

const json = { headers: { "Content-Type": "application/json" }, timeout: "60s" };

export function setup() {
  const run = Date.now();
  const password = `k6-${run}-${encoding.b64encode(randomBytes(16), "rawurl")}`;
  const emails = [];
  for (let i = 0; i < ACCOUNTS; i++) {
    const email = `k6-${run}-${i}@example.com`;
    const res = http.post(`${BASE}/auth/register`, JSON.stringify({ email, password }), json);
    if (res.status !== 201) exec.test.abort(`register failed with ${res.status}`);
    emails.push(email);
  }
  return { emails, password };
}

export function login({ emails, password }) {
  const email = emails[exec.scenario.iterationInTest % emails.length];
  const res = http.post(`${BASE}/auth/login`, JSON.stringify({ email, password }), json);
  check(res, {
    "login 200": (r) => r.status === 200,
    "rate limited 429": (r) => r.status === 429,
  });
}

export function probe() {
  const res = http.get(`${BASE}/health`, { timeout: "60s" });
  health.add(res.timings.duration);
  sleep(0.1);
}
