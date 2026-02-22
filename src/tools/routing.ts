// This file is no longer used in v2. Routing tools have been moved to pcb.ts.
// Kept as empty export for backwards compatibility during transition.
import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import type { KicadBridge } from "../kicad/bridge.js";

export function registerRoutingTools(_server: McpServer, _bridge: KicadBridge): void {
  // Removed in v2 - see pcb.ts
}
