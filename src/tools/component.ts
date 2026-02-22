// This file is no longer used in v2. All component tools have been moved to schematic.ts and pcb.ts.
// Kept as empty export for backwards compatibility during transition.
import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import type { KicadBridge } from "../kicad/bridge.js";

export function registerComponentTools(_server: McpServer, _bridge: KicadBridge): void {
  // Removed in v2 - see schematic.ts and pcb.ts
}
