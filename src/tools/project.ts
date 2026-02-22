import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import type { KicadBridge } from "../kicad/bridge.js";
import {
  CreateProjectSchema,
  SaveSchema,
  PreviewSchematicSchema,
  PreviewPcbSchema,
} from "../schemas/tools.js";
import type {
  CreateProjectInput,
  SaveInput,
  PreviewSchematicInput,
  PreviewPcbInput,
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

export function registerProjectTools(server: McpServer, bridge: KicadBridge): void {
  server.registerTool(
    "kicad_create_project",
    {
      title: "Create KiCad Project",
      description:
        "Create a new KiCad project with schematic (.kicad_sch), PCB (.kicad_pcb), and " +
        "project (.kicad_pro) files. This is the first step in any PCB design workflow. " +
        "TIP: Call kicad_help first to see the full workflow guide. " +
        "After creating a project: 1) Add symbols with kicad_add_symbol, 2) Wire them with " +
        "kicad_connect_pins (NOT kicad_add_wire), 3) Add power symbols (GND, VCC), " +
        "4) kicad_preview_schematic to verify, 5) kicad_assign_footprints, 6) kicad_save, " +
        "7) kicad_update_pcb_from_schematic, 8) Layout PCB with kicad_place_component.",
      inputSchema: CreateProjectSchema,
      annotations: {
        readOnlyHint: false,
        destructiveHint: false,
        idempotentHint: false,
        openWorldHint: false,
      },
    },
    async (params: CreateProjectInput) => {
      try {
        const result = await bridge.execute("create_project", {
          project_name: params.project_name,
          board_width: params.board_width,
          board_height: params.board_height,
        });
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );

  server.registerTool(
    "kicad_save",
    {
      title: "Save Project",
      description: "Save both schematic and PCB files to disk.",
      inputSchema: SaveSchema,
      annotations: {
        readOnlyHint: false,
        destructiveHint: false,
        idempotentHint: true,
        openWorldHint: false,
      },
    },
    async (_params: SaveInput) => {
      try {
        const result = await bridge.execute("save");
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );

  server.registerTool(
    "kicad_preview_schematic",
    {
      title: "Preview Schematic",
      description:
        "Render the current schematic as a PNG image and return it inline. " +
        "IMPORTANT: Claude should call this tool after completing wiring (kicad_connect_pins) " +
        "to visually verify the design looks correct. Always preview before moving on to the " +
        "next design step. Returns a PNG image that both Claude and the user can see in chat.",
      inputSchema: PreviewSchematicSchema,
      annotations: {
        readOnlyHint: true,
        destructiveHint: false,
        idempotentHint: true,
        openWorldHint: false,
      },
    },
    async (_params: PreviewSchematicInput) => {
      try {
        const result = await bridge.execute("preview_schematic");
        const imageData = result.image_data as string;
        const mimeType = result.mime_type as string;
        const summary = result.summary as string;
        return {
          content: [
            {
              type: "image" as const,
              data: imageData,
              mimeType,
            },
            {
              type: "text" as const,
              text: summary,
            },
          ],
        };
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );

  server.registerTool(
    "kicad_preview_pcb",
    {
      title: "Preview PCB",
      description:
        "Render the current PCB layout as a PNG image (3D top-down view) and return it inline. " +
        "IMPORTANT: Always call this after PCB changes (place_component, add_trace, set_board_outline) " +
        "to visually verify the layout looks correct before proceeding. " +
        "Returns a PNG image that both Claude and the user can see in chat. " +
        "Note: This reads the saved .kicad_pcb file, so call kicad_save first if using file-based mode.",
      inputSchema: PreviewPcbSchema,
      annotations: {
        readOnlyHint: true,
        destructiveHint: false,
        idempotentHint: true,
        openWorldHint: false,
      },
    },
    async (params: PreviewPcbInput) => {
      try {
        const result = await bridge.execute("preview_pcb", {
          width: params.width,
          height: params.height,
        });
        const imageData = result.image_data as string;
        const mimeType = result.mime_type as string;
        const summary = result.summary as string;
        return {
          content: [
            {
              type: "image" as const,
              data: imageData,
              mimeType,
            },
            {
              type: "text" as const,
              text: summary,
            },
          ],
        };
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );
}
