import http from "node:http";
import type { Logger } from "../app/logging/logger";
import type { HealthService } from "./health";

export function startHealthServer(
  port: number,
  health: HealthService,
  logger: Logger,
): http.Server {
  const server = http.createServer((req, res) => {
    const path = (req.url ?? "/").split("?")[0];
    if (path === "/" || path === "/healthz") {
      if (req.method !== "GET" && req.method !== "HEAD") {
        res.writeHead(405, { "Content-Type": "application/json", Allow: "GET, HEAD" });
        res.end(JSON.stringify({ error: "method not allowed" }));
        return;
      }
      const body = JSON.stringify(health.status());
      res.writeHead(200, {
        "Content-Type": "application/json",
        "Cache-Control": "no-store",
        Allow: "GET, HEAD",
      });
      res.end(req.method === "HEAD" ? undefined : body);
      return;
    }
    res.writeHead(404, { "Content-Type": "application/json" });
    res.end(JSON.stringify({ error: "not found" }));
  });

  server.listen(port, () => {
    logger.info(`Health server listening on port ${port}`);
  });

  return server;
}

export function closeHealthServer(server: http.Server, timeoutMs = 3_000): Promise<void> {
  return new Promise((resolve) => {
    let settled = false;
    const done = (): void => {
      if (settled) return;
      settled = true;
      resolve();
    };
    const timer = setTimeout(() => {
      server.closeAllConnections?.();
      done();
    }, timeoutMs);
    timer.unref?.();
    server.close(() => {
      clearTimeout(timer);
      done();
    });
    if (typeof server.closeIdleConnections === "function") {
      server.closeIdleConnections();
    }
  });
}
