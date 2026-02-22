/** Configuration for the KiCad MCP server */
export interface KicadConfig {
  kicad_python_path: string;
  kicad_cli_path: string;
  kicad_symbols_path: string;
  kicad_footprints_path: string;
  projects_dir: string;
  default_board_width: number;
  default_board_height: number;
  snapeda_api_key: string;
  lcsc_api_key: string;
  lcsc_api_secret: string;
  use_ipc_api?: boolean;
}

/** Command sent to the Python bridge */
export interface BridgeCommand {
  id: number;
  method: string;
  params: Record<string, unknown>;
}

/** Response from the Python bridge */
export interface BridgeResponse {
  id: number;
  result?: Record<string, unknown>;
  error?: {
    code: number;
    message: string;
  };
}

/** Position on the schematic or PCB */
export interface Position {
  x: number;
  y: number;
}

/** Pin info returned from bridge */
export interface PinInfo {
  name: string;
  number: string;
  position: Position;
  type: string;
}

/** Symbol info on schematic */
export interface SymbolInfo {
  reference: string;
  value: string;
  lib_id: string;
  position: Position;
  rotation: number;
  uuid: string;
  pins: PinInfo[];
}

/** Wire info on schematic */
export interface WireInfo {
  start: Position;
  end: Position;
  uuid: string;
}

/** Label info on schematic */
export interface LabelInfo {
  name: string;
  type: string;
  position: Position;
  uuid: string;
}

/** Component info on PCB */
export interface ComponentInfo {
  reference: string;
  value: string;
  footprint: string;
  position: Position;
  rotation: number;
  side: string;
}

/** Net info */
export interface NetInfo {
  name: string;
  code: number;
}

/** Board info summary */
export interface BoardInfo {
  board_width: number;
  board_height: number;
  components: ComponentInfo[];
  nets: NetInfo[];
  track_count: number;
  via_count: number;
}

/** Generic tool result */
export interface ToolResult {
  success: boolean;
  message: string;
  [key: string]: unknown;
}
