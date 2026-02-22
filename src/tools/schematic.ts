import type { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import type { KicadBridge } from "../kicad/bridge.js";
import {
  AddSymbolSchema,
  AddWireSchema,
  ConnectPinsSchema,
  AddPowerSymbolSchema,
  AddLabelSchema,
  AddNoConnectSchema,
  GetSchematicInfoSchema,
  AnnotateSchema,
  RunErcSchema,
  AssignFootprintsSchema,
  OpenSchematicEditorSchema,
  RefreshSchematicSchema,
} from "../schemas/tools.js";
import type {
  AddSymbolInput,
  AddWireInput,
  ConnectPinsInput,
  AddPowerSymbolInput,
  AddLabelInput,
  AddNoConnectInput,
  GetSchematicInfoInput,
  AnnotateInput,
  RunErcInput,
  AssignFootprintsInput,
  OpenSchematicEditorInput,
  RefreshSchematicInput,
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

export function registerSchematicTools(server: McpServer, bridge: KicadBridge): void {
  server.registerTool(
    "kicad_add_symbol",
    {
      title: "Add Symbol to Schematic",
      description:
        "Add or update a component symbol in the schematic. If a symbol with the same reference " +
        "already exists, it is updated in place with UUIDs preserved. Looks up the symbol " +
        "definition from KiCad's built-in libraries. Returns pin positions for wiring with " +
        "kicad_connect_pins. Supports custom properties (e.g., LCSC part number). Example " +
        "lib_ids: 'Device:R', 'Device:C', 'Device:LED', 'Amplifier_Operational:LM358'. " +
        "After placing all symbols, use kicad_connect_pins to wire them, then call " +
        "kicad_preview_schematic to visually verify the design.",
      inputSchema: AddSymbolSchema,
      annotations: {
        readOnlyHint: false,
        destructiveHint: false,
        idempotentHint: true,
        openWorldHint: false,
      },
    },
    async (params: AddSymbolInput) => {
      try {
        const result = await bridge.execute("add_symbol", {
          lib_id: params.lib_id,
          reference: params.reference,
          value: params.value,
          x: params.x,
          y: params.y,
          rotation: params.rotation,
          footprint: params.footprint,
          properties: params.properties,
        });
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );

  server.registerTool(
    "kicad_add_wire",
    {
      title: "Add Wire to Schematic",
      description:
        "Add a wire connecting two points in the schematic. Wires create electrical connections " +
        "when they touch symbol pins. IMPORTANT: Prefer kicad_connect_pins instead — it automatically " +
        "looks up pin positions and routes wires. Only use kicad_add_wire for manual wire routing " +
        "when you need precise control over wire placement (e.g., bus wiring or junction points).",
      inputSchema: AddWireSchema,
      annotations: {
        readOnlyHint: false,
        destructiveHint: false,
        idempotentHint: false,
        openWorldHint: false,
      },
    },
    async (params: AddWireInput) => {
      try {
        const result = await bridge.execute("add_wire", {
          start_x: params.start_x,
          start_y: params.start_y,
          end_x: params.end_x,
          end_y: params.end_y,
        });
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );

  server.registerTool(
    "kicad_connect_pins",
    {
      title: "Connect Two Pins",
      description:
        "Connect two component pins with orthogonal wires. THIS IS THE PREFERRED WAY TO WIRE " +
        "COMPONENTS — always use this instead of kicad_add_wire when connecting component pins. " +
        "Just specify the reference designator and pin number for each end. The tool automatically " +
        "looks up both pin positions and auto-routes orthogonal (L-shaped) wires between them. " +
        "Example: from_ref='R1', from_pin='1', to_ref='U1', to_pin='8' connects R1 pin 1 to U1 pin 8. " +
        "After completing all wiring, call kicad_preview_schematic to visually verify the design.",
      inputSchema: ConnectPinsSchema,
      annotations: {
        readOnlyHint: false,
        destructiveHint: false,
        idempotentHint: false,
        openWorldHint: false,
      },
    },
    async (params: ConnectPinsInput) => {
      try {
        const result = await bridge.execute("connect_pins", {
          from_ref: params.from_ref,
          from_pin: params.from_pin,
          to_ref: params.to_ref,
          to_pin: params.to_pin,
        });
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );

  server.registerTool(
    "kicad_add_power_symbol",
    {
      title: "Add Power Symbol",
      description:
        "Add a power symbol (VCC, GND, +3V3, +5V, etc.) to the schematic. Power symbols " +
        "create global net connections. Common net names: 'GND', 'VCC', '+3V3', '+5V', '+12V'.",
      inputSchema: AddPowerSymbolSchema,
      annotations: {
        readOnlyHint: false,
        destructiveHint: false,
        idempotentHint: false,
        openWorldHint: false,
      },
    },
    async (params: AddPowerSymbolInput) => {
      try {
        const result = await bridge.execute("add_power_symbol", {
          net_name: params.net_name,
          x: params.x,
          y: params.y,
          rotation: params.rotation,
        });
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );

  server.registerTool(
    "kicad_add_label",
    {
      title: "Add Net Label",
      description:
        "Add a net label to create named connections in the schematic. All labels with the same " +
        "name are electrically connected. Use 'global' type for inter-sheet connections.",
      inputSchema: AddLabelSchema,
      annotations: {
        readOnlyHint: false,
        destructiveHint: false,
        idempotentHint: false,
        openWorldHint: false,
      },
    },
    async (params: AddLabelInput) => {
      try {
        const result = await bridge.execute("add_label", {
          name: params.name,
          x: params.x,
          y: params.y,
          rotation: params.rotation,
          type: params.type,
        });
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );

  server.registerTool(
    "kicad_add_no_connect",
    {
      title: "Add No-Connect Flag",
      description: "Add a no-connect flag to an unused pin to suppress ERC warnings.",
      inputSchema: AddNoConnectSchema,
      annotations: {
        readOnlyHint: false,
        destructiveHint: false,
        idempotentHint: false,
        openWorldHint: false,
      },
    },
    async (params: AddNoConnectInput) => {
      try {
        const result = await bridge.execute("add_no_connect", {
          x: params.x,
          y: params.y,
        });
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );

  server.registerTool(
    "kicad_get_schematic_info",
    {
      title: "Get Schematic Info",
      description:
        "Query the current schematic state. Returns all symbols with their pin positions, " +
        "wires, labels, and power symbols. Use this to understand the current design before " +
        "making changes.",
      inputSchema: GetSchematicInfoSchema,
      annotations: {
        readOnlyHint: true,
        destructiveHint: false,
        idempotentHint: true,
        openWorldHint: false,
      },
    },
    async (_params: GetSchematicInfoInput) => {
      try {
        const result = await bridge.execute("get_schematic_info");
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );

  server.registerTool(
    "kicad_annotate",
    {
      title: "Annotate Schematic",
      description: "Auto-assign reference designators to any unannotated symbols in the schematic.",
      inputSchema: AnnotateSchema,
      annotations: {
        readOnlyHint: false,
        destructiveHint: false,
        idempotentHint: true,
        openWorldHint: false,
      },
    },
    async (_params: AnnotateInput) => {
      try {
        const result = await bridge.execute("annotate");
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );

  server.registerTool(
    "kicad_run_erc",
    {
      title: "Run ERC",
      description:
        "Run Electrical Rules Check (ERC) on the schematic using kicad-cli. " +
        "Reports errors like unconnected pins, conflicting outputs, etc.",
      inputSchema: RunErcSchema,
      annotations: {
        readOnlyHint: true,
        destructiveHint: false,
        idempotentHint: true,
        openWorldHint: false,
      },
    },
    async (_params: RunErcInput) => {
      try {
        const result = await bridge.execute("run_erc");
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );

  server.registerTool(
    "kicad_assign_footprints",
    {
      title: "Assign Footprints",
      description:
        "Assign or update footprints on schematic symbols. Each assignment maps a reference " +
        "designator to a footprint. Example: {reference: 'R1', footprint: 'Resistor_SMD:R_0805_2012Metric'}.",
      inputSchema: AssignFootprintsSchema,
      annotations: {
        readOnlyHint: false,
        destructiveHint: false,
        idempotentHint: true,
        openWorldHint: false,
      },
    },
    async (params: AssignFootprintsInput) => {
      try {
        const result = await bridge.execute("assign_footprints", {
          assignments: params.assignments,
        });
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );

  // --- Open Schematic Editor ---

  server.registerTool(
    "kicad_open_schematic_editor",
    {
      title: "Open Schematic Editor",
      description:
        "Launch KiCad's schematic editor (eeschema) with the current schematic for live viewing. " +
        "Call this after kicad_create_project to open the schematic. After making edits, call " +
        "kicad_refresh_schematic to reload the editor and see the latest changes.",
      inputSchema: OpenSchematicEditorSchema,
      annotations: {
        readOnlyHint: false,
        destructiveHint: false,
        idempotentHint: false,
        openWorldHint: true,
      },
    },
    async (_params: OpenSchematicEditorInput) => {
      try {
        const result = await bridge.execute("open_schematic_editor", {});
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );

  // --- Refresh Schematic Editor ---

  server.registerTool(
    "kicad_refresh_schematic",
    {
      title: "Refresh Schematic Editor",
      description:
        "Refresh the schematic editor (eeschema) to show the latest changes. " +
        "Kills and relaunches eeschema so it reloads from disk. " +
        "Call this after completing a batch of schematic edits to see the result. " +
        "Requires kicad_open_schematic_editor to have been called first.",
      inputSchema: RefreshSchematicSchema,
      annotations: {
        readOnlyHint: false,
        destructiveHint: false,
        idempotentHint: true,
        openWorldHint: true,
      },
    },
    async (_params: RefreshSchematicInput) => {
      try {
        const result = await bridge.execute("refresh_schematic", {});
        return formatResult(result);
      } catch (err: unknown) {
        return formatError(err instanceof Error ? err.message : String(err));
      }
    }
  );
}
