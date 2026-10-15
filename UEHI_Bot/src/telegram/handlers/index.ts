import type { Bot } from "grammy";
import { registerCommands, type HandlerDeps } from "./commands";
import { registerMessageHandlers } from "./message";

export function registerHandlers(bot: Bot, deps: HandlerDeps): void {
  registerCommands(bot, deps);
  registerMessageHandlers(bot, deps);
}

export type { HandlerDeps } from "./commands";