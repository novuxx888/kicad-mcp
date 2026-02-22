import { z } from "zod";

// ============================================================
// Project Tools
// ============================================================

export const CreateProjectSchema = z.object({
  project_name: z.string()
    .min(1, "Project name cannot be empty")
    .max(100, "Project name too long")
    .regex(/^[a-zA-Z0-9_\-]+$/, "Project name must contain only letters, numbers, hyphens, and underscores")
    .describe("Name for the new KiCad project"),
  board_width: z.number().min(1).max(1000).optional()
    .describe("Initial board width in mm (default: 100)"),
  board_height: z.number().min(1).max(1000).optional()
    .describe("Initial board height in mm (default: 80)"),
}).strict();

export const SaveSchema = z.object({}).strict();

export const PreviewSchematicSchema = z.object({}).strict();

export const PreviewPcbSchema = z.object({
  width: z.number().min(256).max(4096).default(1024)
    .describe("Image width in pixels (default: 1024)"),
  height: z.number().min(256).max(4096).default(1024)
    .describe("Image height in pixels (default: 1024)"),
}).strict();

// ============================================================
// Schematic Tools
// ============================================================

export const AddSymbolSchema = z.object({
  lib_id: z.string()
    .regex(/^[^:]+:[^:]+$/, "lib_id must be in 'Library:Symbol' format (e.g., 'Device:R')")
    .describe("Symbol library ID (e.g., 'Device:R', 'Device:C', 'Amplifier_Operational:LM358')"),
  reference: z.string()
    .regex(/^[A-Z]+\d+$/, "Reference must be format like R1, C2, U3")
    .describe("Reference designator (e.g., R1, C1, U1)"),
  value: z.string().min(1)
    .describe("Component value (e.g., '10k', '100nF', 'LM358')"),
  x: z.number().min(-500).max(500)
    .describe("X position in mm on schematic"),
  y: z.number().min(-500).max(500)
    .describe("Y position in mm on schematic"),
  rotation: z.number().default(0)
    .describe("Rotation in degrees (0, 90, 180, 270)"),
  footprint: z.string().optional()
    .describe("Footprint to assign (e.g., 'Resistor_SMD:R_0805_2012Metric')"),
  properties: z.record(z.string(), z.string()).optional()
    .describe("Custom properties to set on the symbol (e.g., {\"LCSC\": \"C8734\", \"MPN\": \"RC0805FR-0710KL\"})"),
}).strict();

export const AddWireSchema = z.object({
  start_x: z.number().min(-500).max(500).describe("Wire start X in mm"),
  start_y: z.number().min(-500).max(500).describe("Wire start Y in mm"),
  end_x: z.number().min(-500).max(500).describe("Wire end X in mm"),
  end_y: z.number().min(-500).max(500).describe("Wire end Y in mm"),
}).strict();

export const AddPowerSymbolSchema = z.object({
  net_name: z.string().min(1)
    .describe("Power net name (e.g., 'GND', 'VCC', '+3V3', '+5V')"),
  x: z.number().min(-500).max(500).describe("X position in mm"),
  y: z.number().min(-500).max(500).describe("Y position in mm"),
  rotation: z.number().default(0)
    .describe("Rotation in degrees (default: 0)"),
}).strict();

export const AddLabelSchema = z.object({
  name: z.string().min(1).describe("Label name / net name"),
  x: z.number().min(-500).max(500).describe("X position in mm"),
  y: z.number().min(-500).max(500).describe("Y position in mm"),
  rotation: z.number().default(0).describe("Rotation in degrees"),
  type: z.enum(["local", "global"]).default("local")
    .describe("Label type: 'local' or 'global'"),
}).strict();

export const AddNoConnectSchema = z.object({
  x: z.number().min(-500).max(500).describe("X position in mm"),
  y: z.number().min(-500).max(500).describe("Y position in mm"),
}).strict();

export const ConnectPinsSchema = z.object({
  from_ref: z.string().min(1)
    .describe("Source component reference (e.g., 'R1', 'U1')"),
  from_pin: z.string().min(1)
    .describe("Source pin number (e.g., '1', '2')"),
  to_ref: z.string().min(1)
    .describe("Destination component reference (e.g., 'U1', 'C1')"),
  to_pin: z.string().min(1)
    .describe("Destination pin number (e.g., '8', '1')"),
}).strict();

export const GetSchematicInfoSchema = z.object({}).strict();

export const AnnotateSchema = z.object({}).strict();

export const RunErcSchema = z.object({}).strict();

export const AssignFootprintsSchema = z.object({
  assignments: z.array(z.object({
    reference: z.string().describe("Component reference (e.g., 'R1')"),
    footprint: z.string().describe("Footprint to assign (e.g., 'Resistor_SMD:R_0805_2012Metric')"),
  })).min(1).describe("Array of reference-to-footprint assignments"),
}).strict();

// ============================================================
// PCB Tools
// ============================================================

export const UpdatePcbFromSchematicSchema = z.object({}).strict();

export const SetBoardOutlineSchema = z.object({
  width: z.number().min(1).max(1000).describe("Board width in mm"),
  height: z.number().min(1).max(1000).describe("Board height in mm"),
  shape: z.enum(["rectangle", "rounded_rectangle"]).default("rectangle")
    .describe("Board shape"),
  corner_radius: z.number().min(0).max(50).optional()
    .describe("Corner radius in mm (for rounded_rectangle)"),
}).strict();

export const PlaceComponentSchema = z.object({
  reference: z.string().describe("Component reference (e.g., 'R1')"),
  x: z.number().min(-1000).max(1000).describe("X position in mm"),
  y: z.number().min(-1000).max(1000).describe("Y position in mm"),
  rotation: z.number().default(0).describe("Rotation in degrees"),
  side: z.enum(["front", "back"]).default("front").describe("Board side"),
}).strict();

export const AddTraceSchema = z.object({
  start_x: z.number().min(-1000).max(1000).describe("Start X in mm"),
  start_y: z.number().min(-1000).max(1000).describe("Start Y in mm"),
  end_x: z.number().min(-1000).max(1000).describe("End X in mm"),
  end_y: z.number().min(-1000).max(1000).describe("End Y in mm"),
  width: z.number().min(0.05).max(10).default(0.25).describe("Trace width in mm"),
  layer: z.enum(["F.Cu", "B.Cu"]).default("F.Cu").describe("Copper layer"),
  net_name: z.string().optional().describe("Net name for the trace"),
}).strict();

export const AddViaSchema = z.object({
  x: z.number().min(-1000).max(1000).describe("X position in mm"),
  y: z.number().min(-1000).max(1000).describe("Y position in mm"),
  size: z.number().min(0.2).max(5).default(0.8).describe("Via size in mm"),
  drill: z.number().min(0.1).max(3).default(0.4).describe("Drill diameter in mm"),
  net_name: z.string().optional().describe("Net name for the via"),
}).strict();

export const GetBoardInfoSchema = z.object({}).strict();

export const RunDrcSchema = z.object({}).strict();

export const IpcStatusSchema = z.object({}).strict();

export const OpenProjectSchema = z.object({
  wait_seconds: z.number().min(1).max(30).default(5)
    .describe("Seconds to wait for KiCad to start before attempting IPC connection (default: 5)"),
}).strict();

export const OpenPcbEditorSchema = z.object({
  wait_seconds: z.number().min(1).max(30).default(5)
    .describe("Seconds to wait for pcbnew to start before attempting IPC connection (default: 5)"),
}).strict();

export const OpenSchematicEditorSchema = z.object({}).strict();

export const RefreshSchematicSchema = z.object({}).strict();

// ============================================================
// IPC-Only PCB Tools (require live KiCad connection)
// ============================================================

export const AddZoneSchema = z.object({
  net_name: z.string().min(1).describe("Net name for the copper zone (e.g., 'GND', 'VCC')"),
  layer: z.enum(["F.Cu", "B.Cu", "In1.Cu", "In2.Cu"]).default("F.Cu")
    .describe("Copper layer for the zone"),
  points: z.array(z.object({
    x: z.number().min(-1000).max(1000).describe("X coordinate in mm"),
    y: z.number().min(-1000).max(1000).describe("Y coordinate in mm"),
  })).min(3).describe("Zone outline points (minimum 3 for a polygon)"),
  priority: z.number().min(0).max(10).default(0)
    .describe("Zone priority (higher fills over lower)"),
  min_clearance: z.number().min(0).max(10).optional()
    .describe("Minimum clearance in mm (overrides board default)"),
}).strict();

export const AddTextSchema = z.object({
  text: z.string().min(1).describe("Text content to display"),
  x: z.number().min(-1000).max(1000).describe("X position in mm"),
  y: z.number().min(-1000).max(1000).describe("Y position in mm"),
  layer: z.enum(["F.SilkS", "B.SilkS", "F.Cu", "B.Cu", "F.Fab", "B.Fab", "F.Mask", "B.Mask"])
    .default("F.SilkS").describe("Layer for the text"),
  size: z.number().min(0.1).max(50).default(1.0)
    .describe("Text height in mm"),
  thickness: z.number().min(0.01).max(5).default(0.15)
    .describe("Text stroke thickness in mm"),
  rotation: z.number().default(0).describe("Rotation in degrees"),
}).strict();

export const AddGraphicSchema = z.object({
  shape: z.enum(["line", "circle", "arc", "rectangle"])
    .describe("Type of graphic shape"),
  layer: z.enum([
    "F.SilkS", "B.SilkS", "F.Cu", "B.Cu", "F.Fab", "B.Fab",
    "F.Mask", "B.Mask", "Edge.Cuts", "F.CrtYd", "B.CrtYd",
  ]).default("F.SilkS").describe("Layer for the graphic"),
  width: z.number().min(0.01).max(10).default(0.12)
    .describe("Line/stroke width in mm"),
  start_x: z.number().min(-1000).max(1000).optional()
    .describe("Start X in mm (for line, rectangle)"),
  start_y: z.number().min(-1000).max(1000).optional()
    .describe("Start Y in mm (for line, rectangle)"),
  end_x: z.number().min(-1000).max(1000).optional()
    .describe("End X in mm (for line, rectangle)"),
  end_y: z.number().min(-1000).max(1000).optional()
    .describe("End Y in mm (for line, rectangle)"),
  center_x: z.number().min(-1000).max(1000).optional()
    .describe("Center X in mm (for circle, arc)"),
  center_y: z.number().min(-1000).max(1000).optional()
    .describe("Center Y in mm (for circle, arc)"),
  radius: z.number().min(0.01).max(1000).optional()
    .describe("Radius in mm (for circle, arc)"),
  start_angle: z.number().optional()
    .describe("Start angle in degrees (for arc)"),
  end_angle: z.number().optional()
    .describe("End angle in degrees (for arc)"),
}).strict();

export const DeleteItemsSchema = z.object({
  item_type: z.enum(["footprint", "track", "via", "zone", "text", "graphic"])
    .describe("Type of items to delete"),
  references: z.array(z.string()).optional()
    .describe("Component references to delete (for footprint type, e.g., ['R1', 'C2'])"),
  at_position: z.object({
    x: z.number().describe("X position in mm"),
    y: z.number().describe("Y position in mm"),
    radius: z.number().min(0).default(1).describe("Search radius in mm"),
  }).optional().describe("Delete items near this position"),
  all_of_type: z.boolean().default(false)
    .describe("Delete ALL items of the specified type (use with caution)"),
}).strict();

export const GetPadsSchema = z.object({
  reference: z.string().optional()
    .describe("Component reference to query pads for (e.g., 'U1'). If omitted, returns all pads."),
}).strict();

export const RefillZonesSchema = z.object({}).strict();

export const SetLayerCountSchema = z.object({
  count: z.number().min(1).max(32)
    .describe("Number of copper layers (1, 2, 4, 6, etc.)"),
}).strict();

// ============================================================
// Library Search Tools
// ============================================================

export const SearchSymbolSchema = z.object({
  query: z.string().min(1).describe("Search query (e.g., 'resistor', 'STM32', 'LDO')"),
  limit: z.number().min(1).max(100).default(20).describe("Max results to return"),
}).strict();

export const SearchFootprintSchema = z.object({
  query: z.string().min(1).describe("Search query (e.g., '0805', 'SOIC-8', 'QFP')"),
  limit: z.number().min(1).max(100).default(20).describe("Max results to return"),
}).strict();

export const SnapedaSearchSchema = z.object({
  query: z.string().min(1).describe("Part number or description to search"),
  limit: z.number().min(1).max(50).default(10).describe("Max results"),
}).strict();

export const SnapedaDownloadSchema = z.object({
  part_url: z.string().url().describe("SnapEDA part page URL"),
  format: z.literal("kicad").default("kicad").describe("Download format"),
}).strict();

// ============================================================
// JLCPCB / LCSC Manufacturing Tools
// ============================================================

export const JlcpcbSearchSchema = z.object({
  query: z.string().min(1).describe("Part number (MPN) or keyword to search"),
  in_stock_only: z.boolean().default(true).describe("Only show in-stock parts"),
  limit: z.number().min(1).max(50).default(10).describe("Max results"),
}).strict();

export const JlcpcbPartDetailsSchema = z.object({
  lcsc_part: z.string().min(1).describe("LCSC part number (e.g., 'C14867')"),
}).strict();

export const JlcpcbCheckBomSchema = z.object({}).strict();

export const ExportJlcpcbSchema = z.object({}).strict();

// ============================================================
// Type exports
// ============================================================

export type CreateProjectInput = z.infer<typeof CreateProjectSchema>;
export type SaveInput = z.infer<typeof SaveSchema>;
export type PreviewSchematicInput = z.infer<typeof PreviewSchematicSchema>;
export type PreviewPcbInput = z.infer<typeof PreviewPcbSchema>;
export type AddSymbolInput = z.infer<typeof AddSymbolSchema>;
export type AddWireInput = z.infer<typeof AddWireSchema>;
export type AddPowerSymbolInput = z.infer<typeof AddPowerSymbolSchema>;
export type AddLabelInput = z.infer<typeof AddLabelSchema>;
export type AddNoConnectInput = z.infer<typeof AddNoConnectSchema>;
export type ConnectPinsInput = z.infer<typeof ConnectPinsSchema>;
export type GetSchematicInfoInput = z.infer<typeof GetSchematicInfoSchema>;
export type AnnotateInput = z.infer<typeof AnnotateSchema>;
export type RunErcInput = z.infer<typeof RunErcSchema>;
export type AssignFootprintsInput = z.infer<typeof AssignFootprintsSchema>;
export type UpdatePcbFromSchematicInput = z.infer<typeof UpdatePcbFromSchematicSchema>;
export type SetBoardOutlineInput = z.infer<typeof SetBoardOutlineSchema>;
export type PlaceComponentInput = z.infer<typeof PlaceComponentSchema>;
export type AddTraceInput = z.infer<typeof AddTraceSchema>;
export type AddViaInput = z.infer<typeof AddViaSchema>;
export type GetBoardInfoInput = z.infer<typeof GetBoardInfoSchema>;
export type RunDrcInput = z.infer<typeof RunDrcSchema>;
export type IpcStatusInput = z.infer<typeof IpcStatusSchema>;
export type OpenProjectInput = z.infer<typeof OpenProjectSchema>;
export type OpenPcbEditorInput = z.infer<typeof OpenPcbEditorSchema>;
export type OpenSchematicEditorInput = z.infer<typeof OpenSchematicEditorSchema>;
export type RefreshSchematicInput = z.infer<typeof RefreshSchematicSchema>;
export type SearchSymbolInput = z.infer<typeof SearchSymbolSchema>;
export type SearchFootprintInput = z.infer<typeof SearchFootprintSchema>;
export type SnapedaSearchInput = z.infer<typeof SnapedaSearchSchema>;
export type SnapedaDownloadInput = z.infer<typeof SnapedaDownloadSchema>;
export type JlcpcbSearchInput = z.infer<typeof JlcpcbSearchSchema>;
export type JlcpcbPartDetailsInput = z.infer<typeof JlcpcbPartDetailsSchema>;
export type JlcpcbCheckBomInput = z.infer<typeof JlcpcbCheckBomSchema>;
export type ExportJlcpcbInput = z.infer<typeof ExportJlcpcbSchema>;
export type AddZoneInput = z.infer<typeof AddZoneSchema>;
export type AddTextInput = z.infer<typeof AddTextSchema>;
export type AddGraphicInput = z.infer<typeof AddGraphicSchema>;
export type DeleteItemsInput = z.infer<typeof DeleteItemsSchema>;
export type GetPadsInput = z.infer<typeof GetPadsSchema>;
export type RefillZonesInput = z.infer<typeof RefillZonesSchema>;
export type SetLayerCountInput = z.infer<typeof SetLayerCountSchema>;
