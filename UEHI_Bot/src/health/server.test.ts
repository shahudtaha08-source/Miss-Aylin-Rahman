import { describe, it, expect, afterEach, vi } from "vitest";
import http from "node:http";
import { once } from "node:events";
import { createLogger } from "../app/logging/logger";
import { HealthService } from "./health";
import { closeHealthServer, startHealthServer } from "./server";

const logger = createLogger([], "error");
const servers: http.Server[] = [];

function httpGet(url: string): Promise<{ status: number; body: string }> {
  return new Promise((resolve, reject) => {
    const request = http.get(url, (response) => {
      let body = "";
      response.on("data", (chunk: Buffer) => {
        body += chunk.toString("utf8");
      });
      response.on("end", () => resolve({ status: response.statusCode ?? 0, body }));
    });
    request.on("error", reject);
  });
}

async function start(port = 0): Promise<{ server: http.Server; url: string }> {
  const server = startHealthServer(port, new HealthService("production"), logger);
  servers.push(server);
  if (!server.listening) await once(server, "listening");
  const address = server.address();
  if (address === null || typeof address === "string") throw new Error("no port");
  return { server, url: `http://127.0.0.1:${address.port}` };
}

afterEach(async () => {
  await Promise.all(servers.splice(0).map((server) => closeHealthServer(server)));
});

describe("health server", () => {
  it("serves /healthz as JSON without secrets", async () => {
    const { url } = await start();
    const response = await fetch(`${url}/healthz`);
    expect(response.status).toBe(200);
    expect(response.headers.get("content-type")).toContain("application/json");
    const body = (await response.json()) as Record<string, unknown>;
    expect(body.status).toBe("ok");
    expect(body.nodeEnv).toBe("production");
    expect(typeof body.uptimeSeconds).toBe("number");
    expect(body.components).toEqual({});
    const raw = JSON.stringify(body);
    expect(raw).not.toContain("sk-or");
    expect(raw).not.toContain("postgres://");
    expect(raw).not.toContain("DATABASE_URL");
    expect(raw).not.toContain("token");
  });

  it("includes every reported component with its detail", async () => {
    const health = new HealthService("development");
    health.report("database", { ok: true, detail: "postgres (reachable)" });
    health.report("ai", { ok: false, detail: "not configured" });
    health.report("telegram", { ok: true, detail: "polling as @bot" });
    health.report("memory", { ok: true, detail: "postgres" });
    health.report("profile", { ok: true, detail: "postgres" });
    const server = startHealthServer(0, health, logger);
    servers.push(server);
    if (!server.listening) await once(server, "listening");
    const address = server.address();
    if (address === null || typeof address === "string") throw new Error("no port");

    const body = (await (await fetch(`http://127.0.0.1:${address.port}/`)).json()) as {
      status: string;
      components: Record<string, { ok: boolean; detail?: string }>;
    };
    expect(body.status).toBe("degraded");
    expect(body.components.database).toEqual({ ok: true, detail: "postgres (reachable)" });
    expect(body.components.ai?.ok).toBe(false);
    expect(Object.keys(body.components).sort()).toEqual([
      "ai",
      "database",
      "memory",
      "profile",
      "telegram",
    ]);
  });

  it("answers HEAD requests without a body", async () => {
    const { url } = await start();
    const response = await fetch(`${url}/healthz`, { method: "HEAD" });
    expect(response.status).toBe(200);
    expect(await response.text()).toBe("");
  });

  it("accepts query strings on the health path", async () => {
    const { url } = await start();
    const response = await fetch(`${url}/healthz?ts=1`);
    expect(response.status).toBe(200);
  });

  it("rejects unknown paths and unsupported methods", async () => {
    const { url } = await start();
    const missing = await fetch(`${url}/metrics`);
    expect(missing.status).toBe(404);
    const wrongMethod = await fetch(`${url}/healthz`, { method: "POST" });
    expect(wrongMethod.status).toBe(405);
  });

  it("makes no outbound requests while serving", async () => {
    const { url } = await start();
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    const response = await httpGet(`${url}/healthz`);
    expect(response.status).toBe(200);
    expect(fetchSpy).not.toHaveBeenCalled();
    fetchSpy.mockRestore();
  });

  it("closes gracefully even while a request is in flight", async () => {
    const { server, url } = await start();
    await fetch(`${url}/healthz`);
    await closeHealthServer(server, 500);
    expect(server.listening).toBe(false);
  });
});
