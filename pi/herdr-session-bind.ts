// @ts-nocheck
// Pi Agent extension: bind current session ID to Herdr terminal labels (hc label).

import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";

const HC_FALLBACK = join(homedir(), "AppData", "Local", "Programs", "herdr-core", "hc.exe");

function resolveHc(): string {
  if (process.platform === "win32" && existsSync(HC_FALLBACK)) {
    return HC_FALLBACK;
  }
  return "hc";
}

function isInteractiveTui(ctx: any): boolean {
  if (typeof ctx?.mode === "string") {
    return ctx.mode === "tui";
  }
  if (typeof ctx?.hasUI === "boolean") {
    return ctx.hasUI;
  }
  return true;
}

export default function (pi) {
  const termId = (process.env.HC_TERMINAL_ID || "").trim();
  if (!termId) {
    return;
  }

  let lastBoundSessionId = "";

  function bindCurrentSession(ctx: any, force = false): void {
    if (!isInteractiveTui(ctx)) {
      return;
    }
    let sessionId = "";
    try {
      const raw = ctx?.sessionManager?.getSessionId?.();
      sessionId = typeof raw === "string" ? raw.trim() : "";
    } catch {
      sessionId = "";
    }
    if (!sessionId) {
      return;
    }
    if (!force && sessionId === lastBoundSessionId) {
      return;
    }

    lastBoundSessionId = sessionId;
    try {
      const child = spawn(
        resolveHc(),
        ["label", termId, "hc_agent=pi", `hc_conv=${sessionId}`],
        {
          detached: true,
          stdio: "ignore",
          windowsHide: true,
        },
      );
      child.on("error", () => {});
      child.unref();
    } catch {
      // Never disrupt Pi session lifecycle
    }
  }

  pi.on("session_start", (_event, ctx) => {
    bindCurrentSession(ctx, true);
  });

  pi.on("agent_start", (_event, ctx) => {
    bindCurrentSession(ctx, false);
  });
}
