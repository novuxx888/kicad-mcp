import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { KicadBridge } from "./kicad/bridge.js";
import { loadConfig } from "./constants.js";
import { registerProjectTools } from "./tools/project.js";
import { registerSchematicTools } from "./tools/schematic.js";
import { registerPcbTools } from "./tools/pcb.js";
import { registerLibraryTools } from "./tools/library.js";
import { registerManufacturingTools } from "./tools/manufacturing.js";
import { readFileSync } from "fs";
import { join, dirname } from "path";
import { fileURLToPath } from "url";
import { z } from "zod";

function loadGuideContent(): string {
  // Try to load CLAUDE.md from project root
  try {
    const thisDir = dirname(fileURLToPath(import.meta.url));
    const projectRoot = join(thisDir, "..");
    return readFileSync(join(projectRoot, "CLAUDE.md"), "utf-8");
  } catch {
    return "CLAUDE.md not found. See tool descriptions for usage guidance.";
  }
}

const GUIDE_CONTENT = loadGuideContent();

async function main(): Promise<void> {
  const config = loadConfig();
  console.error(`[kicad-mcp] KiCad Python: ${config.kicad_python_path}`);
  console.error(`[kicad-mcp] Projects dir: ${config.projects_dir}`);
  console.error(`[kicad-mcp] Symbols: ${config.kicad_symbols_path}`);

  const server = new McpServer({
    name: "kicad-mcp-server",
    version: "2.0.0",
  });

  const bridge = new KicadBridge(config);

  // --- MCP Resource: CLAUDE.md guide ---
  server.registerResource(
    "kicad-guide",
    "kicad://guide",
    {
      description: "KiCad MCP Server architecture, workflow guide, and API reference. " +
        "READ THIS FIRST before using any KiCad tools.",
      mimeType: "text/markdown",
    },
    async () => ({
      contents: [{
        uri: "kicad://guide",
        mimeType: "text/markdown",
        text: GUIDE_CONTENT,
      }],
    })
  );

  // --- Help tool: returns CLAUDE.md on demand ---
  server.registerTool(
    "kicad_help",
    {
      title: "KiCad Help & Workflow Guide",
      description:
        "Returns the full KiCad MCP Server guide including architecture, workflow steps, " +
        "all available tools, and critical implementation details. " +
        "IMPORTANT: Call this tool FIRST at the start of any KiCad design session to understand " +
        "the correct workflow and available tools. " +
        "The guide covers: schematic-first workflow, symbol placement, wiring, footprint assignment, " +
        "PCB layout, IPC live editing, manufacturing export, and common pitfalls.",
      inputSchema: z.object({
        topic: z.enum(["all", "workflow", "tools", "ipc"]).default("all")
          .describe("Topic to get help on: 'all' for full guide, 'workflow' for step-by-step, 'tools' for tool list, 'ipc' for live editing"),
      }),
      annotations: {
        readOnlyHint: true,
        destructiveHint: false,
        idempotentHint: true,
        openWorldHint: false,
      },
    },
    async (params: { topic?: string }) => {
      const topic = params.topic || "all";

      if (topic === "all") {
        return {
          content: [{ type: "text" as const, text: GUIDE_CONTENT }],
        };
      }

      // Extract relevant sections
      const sections = GUIDE_CONTENT.split("\n## ");
      let result = "";

      if (topic === "workflow") {
        result = `# KiCad PCB Design Workflow\n\n` +
          `## Step-by-step:\n` +
          `1. kicad_create_project — Create project files\n` +
          `2. kicad_search_symbol — Find symbols (e.g., 'Device:R')\n` +
          `3. kicad_add_symbol — Place symbols on schematic (use lib_id format 'Library:Symbol')\n` +
          `4. kicad_connect_pins — Wire pins together (NOT kicad_add_wire)\n` +
          `5. kicad_add_power_symbol — Add GND, VCC, etc.\n` +
          `6. kicad_preview_schematic — Verify schematic visually\n` +
          `7. kicad_run_erc — Check for electrical errors\n` +
          `8. kicad_assign_footprints — Assign physical footprints to symbols\n` +
          `9. kicad_save — Save all files\n` +
          `10. kicad_update_pcb_from_schematic — Transfer design to PCB\n` +
          `11. kicad_set_board_outline — Define board size\n` +
          `12. kicad_place_component — Position components on PCB\n` +
          `13. kicad_add_trace / kicad_add_via — Route copper traces\n` +
          `14. kicad_preview_pcb — Verify PCB layout\n` +
          `15. kicad_run_drc — Check design rules\n\n` +
          `## Key rules:\n` +
          `- Use kicad_connect_pins (NOT kicad_add_wire) for connecting components\n` +
          `- Symbol lib_id format: 'Library:Symbol' (e.g., 'Device:R', 'Device:C')\n` +
          `- Always call kicad_preview_schematic after wiring to visually verify\n` +
          `- Always call kicad_preview_pcb after PCB changes to visually verify\n` +
          `- Save before PCB operations\n` +
          `- IPC mode: KiCad must be running with IPC API enabled for live PCB editing\n`;
      } else if (topic === "tools") {
        const toolSection = sections.find(s => s.startsWith("Verified Working Tools"));
        result = toolSection ? `## ${toolSection}` : "Tool list not found in guide.";
      } else if (topic === "ipc") {
        result = `# IPC Live PCB Editing\n\n` +
          `The IPC API allows live editing of PCBs in a running KiCad instance.\n\n` +
          `## Setup:\n` +
          `1. Open KiCad 9\n` +
          `2. Enable IPC API: Preferences > Plugins > Enable KiCad API\n` +
          `3. Open the PCB editor with your board\n` +
          `4. Set use_ipc_api: true in config.json\n\n` +
          `## IPC tools (changes appear live in KiCad):\n` +
          `- kicad_place_component — Move/rotate components\n` +
          `- kicad_add_trace — Draw copper traces\n` +
          `- kicad_add_via — Add vias\n` +
          `- kicad_set_board_outline — Set board size\n` +
          `- kicad_get_board_info — Read board state\n` +
          `- kicad_ipc_status — Check connection\n\n` +
          `## Notes:\n` +
          `- IPC connects to whatever PCB is currently open in KiCad\n` +
          `- Changes are immediately visible in the PCB editor\n` +
          `- PCB-only tools work without create_project when IPC is connected\n`;
      }

      return {
        content: [{ type: "text" as const, text: result }],
      };
    }
  );

  // Register all tool groups
  registerProjectTools(server, bridge);
  registerSchematicTools(server, bridge);
  registerPcbTools(server, bridge);
  registerLibraryTools(server, bridge);
  registerManufacturingTools(server, bridge);

  // Connect via stdio transport
  const transport = new StdioServerTransport();
  await server.connect(transport);

  console.error("[kicad-mcp] Server v2.0 started on stdio transport");

  const shutdown = async (): Promise<void> => {
    console.error("[kicad-mcp] Shutting down...");
    await bridge.shutdown();
    process.exit(0);
  };

  process.on("SIGINT", () => void shutdown());
  process.on("SIGTERM", () => void shutdown());
}

main().catch((error: unknown) => {
  console.error("Fatal error:", error);
  process.exit(1);
});
