import { readFileSync, existsSync } from "node:fs";
import { resolve } from "node:path";
import type { KicadConfig } from "./types.js";

/** Default configuration values */
const DEFAULT_CONFIG: KicadConfig = {
  kicad_python_path: "C:\\Program Files\\KiCad\\9.0\\bin\\python.exe",
  kicad_cli_path: "C:\\Program Files\\KiCad\\9.0\\bin\\kicad-cli.exe",
  kicad_symbols_path: "C:\\Program Files\\KiCad\\9.0\\share\\kicad\\symbols",
  kicad_footprints_path: "C:\\Program Files\\KiCad\\9.0\\share\\kicad\\footprints",
  projects_dir: "C:\\Users\\axbre\\OneDrive\\Documents\\KiCad\\9.0",
  default_board_width: 100,
  default_board_height: 80,
  snapeda_api_key: "",
  lcsc_api_key: "",
  lcsc_api_secret: "",
  use_ipc_api: true,
};

/** Load configuration from file or use defaults */
export function loadConfig(): KicadConfig {
  const configPath = process.env.KICAD_CONFIG_PATH || "./config/config.json";
  const resolvedPath = resolve(configPath);

  if (existsSync(resolvedPath)) {
    try {
      const raw = readFileSync(resolvedPath, "utf-8");
      const parsed = JSON.parse(raw) as Partial<KicadConfig>;
      return { ...DEFAULT_CONFIG, ...parsed };
    } catch (err: unknown) {
      const message = err instanceof Error ? err.message : String(err);
      console.error(`Warning: Failed to load config from ${resolvedPath}: ${message}. Using defaults.`);
    }
  }

  return { ...DEFAULT_CONFIG };
}

/** Bridge command timeout in milliseconds (120s to allow for initial symbol indexing) */
export const BRIDGE_COMMAND_TIMEOUT_MS = 120_000;

/** KiCad PCB layers */
export const PCB_LAYERS = ["F.Cu", "B.Cu", "F.SilkS", "B.SilkS", "F.Mask", "B.Mask"] as const;
export type PcbLayer = (typeof PCB_LAYERS)[number];
