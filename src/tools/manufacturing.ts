import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import type { KicadBridge } from "../kicad/bridge.js";
import {
  JlcpcbSearchSchema,
  JlcpcbPartDetailsSchema,
  JlcpcbCheckBomSchema,
  ExportJlcpcbSchema,
} from "../schemas/tools.js";
import type {
  JlcpcbSearchInput,
  JlcpcbPartDetailsInput,
  JlcpcbCheckBomInput,
  ExportJlcpcbInput,
} from "../schemas/tools.js";

function formatResult(result: Record<string, unknown>) {
  return {
    content: [{ type: "text" as const, text: JSON.stringify(result, null, 2) }],
    structuredContent: result,
  };
}

function formatError(message: string) {
  return {
    isError: true as const,
    content: [{ type: "text" as const, text: message }],
  };
}

export function registerManufacturingTools(server: McpServer, bridge: KicadBridge): void {
  server.registerTool(
    "kicad_jlcpcb_search",
    {
      title: "Search JLCPCB Parts",
      description:
        "Search JLCPCB/LCSC parts catalog by MPN or keyword. Returns part availability, " +
        "pricing, and stock information.",
      inputSchema: JlcpcbSearchSchema,
      annotations: {
        readOnlyHint: true,
        destructiveHint: false,
        idempotentHint: true,
        openWorldHint: true,
      },
    },
    async (params: JlcpcbSearchInput) => {
      try {
        const result = await bridge.execute("jlcpcb_search", {
          query: params.query,
          in_stock_only: params.in_stock_only,
          limit: params.limit,
        });
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );

  server.registerTool(
    "kicad_jlcpcb_part_details",
    {
      title: "JLCPCB Part Details",
      description:
        "Get detailed information about a specific LCSC part including pricing, " +
        "parameters, and datasheet.",
      inputSchema: JlcpcbPartDetailsSchema,
      annotations: {
        readOnlyHint: true,
        destructiveHint: false,
        idempotentHint: true,
        openWorldHint: true,
      },
    },
    async (params: JlcpcbPartDetailsInput) => {
      try {
        const result = await bridge.execute("jlcpcb_part_details", {
          lcsc_part: params.lcsc_part,
        });
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );

  server.registerTool(
    "kicad_jlcpcb_check_bom",
    {
      title: "Check BOM on JLCPCB",
      description:
        "Check all components in the current design against JLCPCB availability. " +
        "Reports which parts are available, out of stock, or not assigned.",
      inputSchema: JlcpcbCheckBomSchema,
      annotations: {
        readOnlyHint: true,
        destructiveHint: false,
        idempotentHint: true,
        openWorldHint: true,
      },
    },
    async (_params: JlcpcbCheckBomInput) => {
      try {
        const result = await bridge.execute("jlcpcb_check_bom");
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );

  server.registerTool(
    "kicad_export_jlcpcb",
    {
      title: "Export for JLCPCB",
      description:
        "Generate all files needed for JLCPCB ordering: Gerber ZIP, BOM CSV, and " +
        "CPL (Component Placement List) CSV. Files are saved in a 'production' " +
        "folder inside the project directory.",
      inputSchema: ExportJlcpcbSchema,
      annotations: {
        readOnlyHint: false,
        destructiveHint: false,
        idempotentHint: true,
        openWorldHint: false,
      },
    },
    async (_params: ExportJlcpcbInput) => {
      try {
        const result = await bridge.execute("export_jlcpcb");
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );
}
