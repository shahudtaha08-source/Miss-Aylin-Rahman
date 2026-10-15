export interface ComponentHealth {
  ok: boolean;
  detail?: string;
}

export interface HealthStatus {
  status: "ok" | "degraded";
  nodeEnv: string;
  uptimeSeconds: number;
  components: Record<string, ComponentHealth>;
}

export class HealthService {
  private readonly components = new Map<string, ComponentHealth>();
  private readonly startedAt = new Date();

  constructor(private readonly nodeEnv: string = process.env.NODE_ENV ?? "development") {}

  report(name: string, health: ComponentHealth): void {
    this.components.set(name, health);
  }

  status(): HealthStatus {
    const allOk = [...this.components.values()].every((component) => component.ok);
    const components: Record<string, ComponentHealth> = {};
    for (const [name, health] of this.components) {
      components[name] = health.ok ? health : { ...health };
    }
    return {
      status: allOk ? "ok" : "degraded",
      nodeEnv: this.nodeEnv,
      uptimeSeconds: Math.floor((Date.now() - this.startedAt.getTime()) / 1000),
      components,
    };
  }
}