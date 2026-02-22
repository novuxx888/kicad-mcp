import { spawn, type ChildProcess } from "node:child_process";
import { resolve, dirname } from "node:path";
import { fileURLToPath } from "node:url";
import { existsSync } from "node:fs";
import type { BridgeCommand, BridgeResponse, KicadConfig } from "../types.js";
import { BRIDGE_COMMAND_TIMEOUT_MS } from "../constants.js";

const __filename = fileURLToPath(import.meta.url);
const __dirname = dirname(__filename);

/**
 * Manages the Python subprocess that interfaces with KiCad.
 * Uses JSON-over-stdin/stdout communication (one JSON object per line).
 */
export class KicadBridge {
  private process: ChildProcess | null = null;
  private commandId = 0;
  private pendingCommands = new Map<number, {
    resolve: (value: Record<string, unknown>) => void;
    reject: (reason: Error) => void;
    timer: ReturnType<typeof setTimeout>;
  }>();
  private buffer = "";
  private config: KicadConfig;
  private bridgePyPath: string;

  constructor(config: KicadConfig) {
    this.config = config;

    // Look for bridge.py: first in dist/kicad/, then in src/kicad/
    const distBridgePath = resolve(__dirname, "bridge.py");
    const srcBridgePath = resolve(__dirname, "..", "..", "src", "kicad", "bridge.py");

    if (existsSync(distBridgePath)) {
      this.bridgePyPath = distBridgePath;
    } else {
      this.bridgePyPath = srcBridgePath;
    }
  }

  /** Start the Python bridge subprocess */
  private start(): void {
    if (this.process) return;

    console.error(`[kicad-bridge] Starting Python bridge: ${this.config.kicad_python_path} ${this.bridgePyPath}`);

    if (!existsSync(this.bridgePyPath)) {
      throw new Error(`Python bridge script not found at: ${this.bridgePyPath}`);
    }

    // Pass config as JSON argument to Python bridge
    const configJson = JSON.stringify(this.config);

    this.process = spawn(this.config.kicad_python_path, [this.bridgePyPath, configJson], {
      stdio: ["pipe", "pipe", "pipe"],
      windowsHide: true,
    });

    // Handle stdout — parse JSON responses line by line
    this.process.stdout?.setEncoding("utf-8");
    this.process.stdout?.on("data", (data: string) => {
      this.buffer += data;
      const lines = this.buffer.split("\n");
      this.buffer = lines.pop() ?? "";

      for (const line of lines) {
        const trimmed = line.trim();
        if (!trimmed) continue;
        this.handleResponse(trimmed);
      }
    });

    // Forward stderr for logging
    this.process.stderr?.setEncoding("utf-8");
    this.process.stderr?.on("data", (data: string) => {
      console.error(`[kicad-py] ${data.trim()}`);
    });

    // Handle process exit
    this.process.on("exit", (code: number | null, signal: NodeJS.Signals | null) => {
      console.error(`[kicad-bridge] Python process exited (code=${code}, signal=${signal})`);
      this.process = null;
      for (const [, pending] of this.pendingCommands) {
        clearTimeout(pending.timer);
        pending.reject(new Error(`Python bridge exited unexpectedly (code=${code})`));
      }
      this.pendingCommands.clear();
    });

    this.process.on("error", (err: Error) => {
      console.error(`[kicad-bridge] Failed to start Python: ${err.message}`);
      this.process = null;
    });
  }

  /** Parse and route a JSON response line */
  private handleResponse(line: string): void {
    let response: BridgeResponse;
    try {
      response = JSON.parse(line) as BridgeResponse;
    } catch {
      console.error(`[kicad-bridge] Invalid JSON from bridge: ${line.substring(0, 200)}`);
      return;
    }

    const pending = this.pendingCommands.get(response.id);
    if (!pending) {
      console.error(`[kicad-bridge] No pending command for id ${response.id}`);
      return;
    }

    clearTimeout(pending.timer);
    this.pendingCommands.delete(response.id);

    if (response.error) {
      pending.reject(new Error(response.error.message));
    } else {
      pending.resolve(response.result ?? {});
    }
  }

  /**
   * Execute a command on the Python bridge.
   * Automatically starts the bridge if not running.
   */
  async execute(method: string, params: Record<string, unknown> = {}): Promise<Record<string, unknown>> {
    if (!this.process) {
      this.start();
    }

    if (!this.process?.stdin?.writable) {
      throw new Error("Python bridge is not available. Check that KiCad Python path is correct.");
    }

    const id = ++this.commandId;
    const command: BridgeCommand = { id, method, params };

    return new Promise<Record<string, unknown>>((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pendingCommands.delete(id);
        reject(new Error(`Command '${method}' timed out after ${BRIDGE_COMMAND_TIMEOUT_MS}ms`));
      }, BRIDGE_COMMAND_TIMEOUT_MS);

      this.pendingCommands.set(id, { resolve, reject, timer });

      const line = JSON.stringify(command) + "\n";
      this.process!.stdin!.write(line, (err: Error | null | undefined) => {
        if (err) {
          clearTimeout(timer);
          this.pendingCommands.delete(id);
          reject(new Error(`Failed to send command to bridge: ${err.message}`));
        }
      });
    });
  }

  /** Get the configured projects directory */
  getProjectsDir(): string {
    return this.config.projects_dir;
  }

  /** Stop the Python bridge subprocess */
  async shutdown(): Promise<void> {
    if (this.process) {
      console.error("[kicad-bridge] Shutting down Python bridge...");
      this.process.stdin?.end();
      this.process.kill();
      this.process = null;
    }
    for (const [, pending] of this.pendingCommands) {
      clearTimeout(pending.timer);
      pending.reject(new Error("Bridge shutdown"));
    }
    this.pendingCommands.clear();
  }
}
