import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import type { KicadBridge } from "../kicad/bridge.js";
import {
  UpdatePcbFromSchematicSchema,
  SetBoardOutlineSchema,
  PlaceComponentSchema,
  AddTraceSchema,
  AddViaSchema,
  GetBoardInfoSchema,
  RunDrcSchema,
  IpcStatusSchema,
  OpenProjectSchema,
  OpenPcbEditorSchema,
  AddZoneSchema,
  AddTextSchema,
  AddGraphicSchema,
  DeleteItemsSchema,
  GetPadsSchema,
  RefillZonesSchema,
  SetLayerCountSchema,
} from "../schemas/tools.js";
import type {
  UpdatePcbFromSchematicInput,
  SetBoardOutlineInput,
  PlaceComponentInput,
  AddTraceInput,
  AddViaInput,
  GetBoardInfoInput,
  RunDrcInput,
  IpcStatusInput,
  OpenProjectInput,
  OpenPcbEditorInput,
  AddZoneInput,
  AddTextInput,
  AddGraphicInput,
  DeleteItemsInput,
  GetPadsInput,
  RefillZonesInput,
  SetLayerCountInput,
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

export function registerPcbTools(server: McpServer, bridge: KicadBridge): void {
  server.registerTool(
    "kicad_update_pcb_from_schematic",
    {
      title: "Update PCB from Schematic",
      description:
        "Import/update the PCB layout from the schematic (equivalent to KiCad's " +
        "'Update PCB from Schematic'). Brings all components and net connections " +
        "from the schematic into the PCB layout. " +
        "After this, use kicad_set_board_outline, kicad_place_component, and kicad_add_trace " +
        "to lay out the PCB. Call kicad_preview_pcb to visually verify the result.",
      inputSchema: UpdatePcbFromSchematicSchema,
      annotations: {
        readOnlyHint: false,
        destructiveHint: false,
        idempotentHint: true,
        openWorldHint: false,
      },
    },
    async (_params: UpdatePcbFromSchematicInput) => {
      try {
        const result = await bridge.execute("update_pcb_from_schematic");
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );

  server.registerTool(
    "kicad_set_board_outline",
    {
      title: "Set Board Outline",
      description:
        "Define the PCB board shape and dimensions. " +
        "When IPC mode is enabled (use_ipc_api: true), changes appear live in KiCad's editor.",
      inputSchema: SetBoardOutlineSchema,
      annotations: {
        readOnlyHint: false,
        destructiveHint: false,
        idempotentHint: true,
        openWorldHint: false,
      },
    },
    async (params: SetBoardOutlineInput) => {
      try {
        const result = await bridge.execute("set_board_outline", {
          width: params.width,
          height: params.height,
          shape: params.shape,
          corner_radius: params.corner_radius,
        });
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );

  server.registerTool(
    "kicad_place_component",
    {
      title: "Place Component on PCB",
      description:
        "Move a component on the PCB to a specific position. The component must already " +
        "exist on the PCB (use kicad_update_pcb_from_schematic first). " +
        "When IPC mode is enabled, the component moves live in KiCad's editor. " +
        "After placing all components, call kicad_preview_pcb to visually verify the layout.",
      inputSchema: PlaceComponentSchema,
      annotations: {
        readOnlyHint: false,
        destructiveHint: false,
        idempotentHint: true,
        openWorldHint: false,
      },
    },
    async (params: PlaceComponentInput) => {
      try {
        const result = await bridge.execute("place_component", {
          reference: params.reference,
          x: params.x,
          y: params.y,
          rotation: params.rotation,
          side: params.side,
        });
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );

  server.registerTool(
    "kicad_add_trace",
    {
      title: "Add Copper Trace",
      description:
        "Add a copper trace between two points on the PCB. Specify width, layer, and " +
        "optionally the net name. " +
        "When IPC mode is enabled, the trace appears live in KiCad's editor. " +
        "After routing traces, call kicad_preview_pcb to visually verify and kicad_run_drc to check design rules.",
      inputSchema: AddTraceSchema,
      annotations: {
        readOnlyHint: false,
        destructiveHint: false,
        idempotentHint: false,
        openWorldHint: false,
      },
    },
    async (params: AddTraceInput) => {
      try {
        const result = await bridge.execute("add_trace", {
          start_x: params.start_x,
          start_y: params.start_y,
          end_x: params.end_x,
          end_y: params.end_y,
          width: params.width,
          layer: params.layer,
          net_name: params.net_name,
        });
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );

  server.registerTool(
    "kicad_add_via",
    {
      title: "Add Via",
      description:
        "Add a via (connection between front and back copper layers) at a specific position. " +
        "When IPC mode is enabled (use_ipc_api: true), the via appears live in KiCad's editor.",
      inputSchema: AddViaSchema,
      annotations: {
        readOnlyHint: false,
        destructiveHint: false,
        idempotentHint: false,
        openWorldHint: false,
      },
    },
    async (params: AddViaInput) => {
      try {
        const result = await bridge.execute("add_via", {
          x: params.x,
          y: params.y,
          size: params.size,
          drill: params.drill,
          net_name: params.net_name,
        });
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );

  server.registerTool(
    "kicad_get_board_info",
    {
      title: "Get Board Info",
      description:
        "Query the current PCB state. Returns board dimensions, components, nets, " +
        "and track/via counts. When IPC mode is enabled, reads live state from KiCad.",
      inputSchema: GetBoardInfoSchema,
      annotations: {
        readOnlyHint: true,
        destructiveHint: false,
        idempotentHint: true,
        openWorldHint: false,
      },
    },
    async (_params: GetBoardInfoInput) => {
      try {
        const result = await bridge.execute("get_board_info");
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );

  server.registerTool(
    "kicad_run_drc",
    {
      title: "Run DRC",
      description:
        "Run Design Rules Check (DRC) on the PCB using kicad-cli. Reports errors like " +
        "clearance violations, unconnected nets, etc.",
      inputSchema: RunDrcSchema,
      annotations: {
        readOnlyHint: true,
        destructiveHint: false,
        idempotentHint: true,
        openWorldHint: false,
      },
    },
    async (_params: RunDrcInput) => {
      try {
        const result = await bridge.execute("run_drc");
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );

  server.registerTool(
    "kicad_ipc_status",
    {
      title: "IPC API Status",
      description:
        "Check the status of the KiCad IPC API connection. Reports whether kicad-python " +
        "is installed, whether IPC mode is enabled in config, and whether a live connection " +
        "to KiCad's PCB editor is active.",
      inputSchema: IpcStatusSchema,
      annotations: {
        readOnlyHint: true,
        destructiveHint: false,
        idempotentHint: true,
        openWorldHint: false,
      },
    },
    async (_params: IpcStatusInput) => {
      try {
        const result = await bridge.execute("ipc_status");
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );

  server.registerTool(
    "kicad_open_project",
    {
      title: "Open KiCad Project",
      description:
        "Launch KiCad with the current project, wait for it to start, then connect via the " +
        "IPC API for live PCB editing. Call this after kicad_create_project and completing the " +
        "schematic to open KiCad and enable live PCB editing. The user will see KiCad open " +
        "with their project loaded.",
      inputSchema: OpenProjectSchema,
      annotations: {
        readOnlyHint: false,
        destructiveHint: false,
        idempotentHint: false,
        openWorldHint: true,
      },
    },
    async (params: OpenProjectInput) => {
      try {
        const result = await bridge.execute("open_project", {
          wait_seconds: params.wait_seconds,
        });
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );

  server.registerTool(
    "kicad_open_pcb_editor",
    {
      title: "Open PCB Editor",
      description:
        "Launch pcbnew (KiCad's PCB editor) directly with the current PCB file, wait for it " +
        "to start, then connect via the IPC API for live editing. Use this when you want to " +
        "go straight to PCB layout without opening the full KiCad project manager. After " +
        "calling this, all PCB tools (kicad_place_component, kicad_add_trace, etc.) will " +
        "update the board live in KiCad's editor.",
      inputSchema: OpenPcbEditorSchema,
      annotations: {
        readOnlyHint: false,
        destructiveHint: false,
        idempotentHint: false,
        openWorldHint: true,
      },
    },
    async (params: OpenPcbEditorInput) => {
      try {
        const result = await bridge.execute("open_pcb_editor", {
          wait_seconds: params.wait_seconds,
        });
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );

  // ---- IPC-Only PCB Tools ----

  server.registerTool(
    "kicad_add_zone",
    {
      title: "Add Copper Zone",
      description:
        "Add a copper fill zone (ground plane, power plane, etc.) to the PCB. " +
        "Requires IPC connection to running KiCad. Specify the net, layer, and " +
        "polygon outline points. After adding zones, call kicad_refill_zones " +
        "to fill them, then kicad_preview_pcb to verify.",
      inputSchema: AddZoneSchema,
      annotations: {
        readOnlyHint: false,
        destructiveHint: false,
        idempotentHint: false,
        openWorldHint: false,
      },
    },
    async (params: AddZoneInput) => {
      try {
        const result = await bridge.execute("add_zone", {
          net_name: params.net_name,
          layer: params.layer,
          points: params.points,
          priority: params.priority,
          min_clearance: params.min_clearance,
        });
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );

  server.registerTool(
    "kicad_add_text",
    {
      title: "Add Text to PCB",
      description:
        "Add text to the PCB (silkscreen labels, fabrication notes, etc.). " +
        "Requires IPC connection to running KiCad. Changes appear live in the editor.",
      inputSchema: AddTextSchema,
      annotations: {
        readOnlyHint: false,
        destructiveHint: false,
        idempotentHint: false,
        openWorldHint: false,
      },
    },
    async (params: AddTextInput) => {
      try {
        const result = await bridge.execute("add_text", {
          text: params.text,
          x: params.x,
          y: params.y,
          layer: params.layer,
          size: params.size,
          thickness: params.thickness,
          rotation: params.rotation,
        });
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );

  server.registerTool(
    "kicad_add_graphic",
    {
      title: "Add Graphic Shape",
      description:
        "Add a graphic shape (line, circle, arc, or rectangle) to the PCB. " +
        "Use for board markings, keep-out areas, or decorative elements. " +
        "Requires IPC connection. For lines/rectangles, use start/end coordinates. " +
        "For circles/arcs, use center/radius.",
      inputSchema: AddGraphicSchema,
      annotations: {
        readOnlyHint: false,
        destructiveHint: false,
        idempotentHint: false,
        openWorldHint: false,
      },
    },
    async (params: AddGraphicInput) => {
      try {
        const result = await bridge.execute("add_graphic", {
          shape: params.shape,
          layer: params.layer,
          width: params.width,
          start_x: params.start_x,
          start_y: params.start_y,
          end_x: params.end_x,
          end_y: params.end_y,
          center_x: params.center_x,
          center_y: params.center_y,
          radius: params.radius,
          start_angle: params.start_angle,
          end_angle: params.end_angle,
        });
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );

  server.registerTool(
    "kicad_delete_items",
    {
      title: "Delete PCB Items",
      description:
        "Delete items from the PCB (footprints, tracks, vias, zones, text, graphics). " +
        "Requires IPC connection. Can delete by reference (footprints), by position " +
        "(items near a point), or all of a type. Use with caution.",
      inputSchema: DeleteItemsSchema,
      annotations: {
        readOnlyHint: false,
        destructiveHint: true,
        idempotentHint: false,
        openWorldHint: false,
      },
    },
    async (params: DeleteItemsInput) => {
      try {
        const result = await bridge.execute("delete_items", {
          item_type: params.item_type,
          references: params.references,
          at_position: params.at_position,
          all_of_type: params.all_of_type,
        });
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );

  server.registerTool(
    "kicad_get_pads",
    {
      title: "Get Pad Positions",
      description:
        "Query pad positions and net assignments from the PCB. Returns each pad's " +
        "position, number, and connected net. Essential for routing — call this to " +
        "find exact pad coordinates before using kicad_add_trace. " +
        "Optionally filter by component reference (e.g., 'U1').",
      inputSchema: GetPadsSchema,
      annotations: {
        readOnlyHint: true,
        destructiveHint: false,
        idempotentHint: true,
        openWorldHint: false,
      },
    },
    async (params: GetPadsInput) => {
      try {
        const result = await bridge.execute("get_pads", {
          reference: params.reference,
        });
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );

  server.registerTool(
    "kicad_refill_zones",
    {
      title: "Refill Copper Zones",
      description:
        "Refill all copper zones on the PCB. Call this after adding zones, " +
        "moving components, or adding traces to recalculate zone fills. " +
        "Requires IPC connection.",
      inputSchema: RefillZonesSchema,
      annotations: {
        readOnlyHint: false,
        destructiveHint: false,
        idempotentHint: true,
        openWorldHint: false,
      },
    },
    async (_params: RefillZonesInput) => {
      try {
        const result = await bridge.execute("refill_zones");
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );

  server.registerTool(
    "kicad_set_layer_count",
    {
      title: "Set Copper Layer Count",
      description:
        "Set the number of copper layers on the PCB (2 for standard, 4 for complex, etc.). " +
        "Must be set before routing on inner layers. Requires IPC connection.",
      inputSchema: SetLayerCountSchema,
      annotations: {
        readOnlyHint: false,
        destructiveHint: false,
        idempotentHint: true,
        openWorldHint: false,
      },
    },
    async (params: SetLayerCountInput) => {
      try {
        const result = await bridge.execute("set_layer_count", {
          count: params.count,
        });
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );
}
