import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import type { KicadBridge } from "../kicad/bridge.js";
import {
  SearchSymbolSchema,
  SearchFootprintSchema,
  SnapedaSearchSchema,
  SnapedaDownloadSchema,
} from "../schemas/tools.js";
import type {
  SearchSymbolInput,
  SearchFootprintInput,
  SnapedaSearchInput,
  SnapedaDownloadInput,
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

export function registerLibraryTools(server: McpServer, bridge: KicadBridge): void {
  server.registerTool(
    "kicad_search_symbol",
    {
      title: "Search Symbols",
      description:
        "Search KiCad's built-in symbol libraries by name, description, or keywords. " +
        "Returns matching symbols with their lib_id and pin information. " +
        "Use this to find the correct lib_id before placing symbols.",
      inputSchema: SearchSymbolSchema,
      annotations: {
        readOnlyHint: true,
        destructiveHint: false,
        idempotentHint: true,
        openWorldHint: false,
      },
    },
    async (params: SearchSymbolInput) => {
      try {
        const result = await bridge.execute("search_symbol", {
          query: params.query,
          limit: params.limit,
        });
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );

  server.registerTool(
    "kicad_search_footprint",
    {
      title: "Search Footprints",
      description:
        "Search KiCad's built-in footprint libraries. Returns matching footprints " +
        "with their lib_id and pad information. Use this to find footprints for " +
        "component assignment.",
      inputSchema: SearchFootprintSchema,
      annotations: {
        readOnlyHint: true,
        destructiveHint: false,
        idempotentHint: true,
        openWorldHint: false,
      },
    },
    async (params: SearchFootprintInput) => {
      try {
        const result = await bridge.execute("search_footprint", {
          query: params.query,
          limit: params.limit,
        });
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );

  server.registerTool(
    "kicad_snapeda_search",
    {
      title: "Search SnapEDA",
      description:
        "Search SnapEDA for symbols and footprints not in KiCad's built-in libraries. " +
        "Useful for specific manufacturer parts.",
      inputSchema: SnapedaSearchSchema,
      annotations: {
        readOnlyHint: true,
        destructiveHint: false,
        idempotentHint: true,
        openWorldHint: true,
      },
    },
    async (params: SnapedaSearchInput) => {
      try {
        const result = await bridge.execute("snapeda_search", {
          query: params.query,
          limit: params.limit,
        });
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );

  server.registerTool(
    "kicad_snapeda_download",
    {
      title: "Download from SnapEDA",
      description:
        "Download a symbol/footprint from SnapEDA and install it into the project's " +
        "local library.",
      inputSchema: SnapedaDownloadSchema,
      annotations: {
        readOnlyHint: false,
        destructiveHint: false,
        idempotentHint: true,
        openWorldHint: true,
      },
    },
    async (params: SnapedaDownloadInput) => {
      try {
        const result = await bridge.execute("snapeda_download", {
          part_url: params.part_url,
          format: params.format,
        });
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );
}
