# KiCad MCP Server v2 — Full Spec for Claude Code

## Overview

Build a production-ready MCP server that lets Claude design complete, manufacturable PCBs through KiCad 9. The key difference from v1: **schematic-first workflow** with real electrical connections, external part sourcing, and JLCPCB manufacturing integration.

## System Details

- **OS**: Windows
- **KiCad Version**: 9.0
- **KiCad Python Path**: `C:\Program Files\KiCad\9.0\bin\python.exe`
- **KiCad Projects Dir**: `C:\Users\axbre\OneDrive\Documents\KiCad\9.0`
- **Node.js**: v22+
- **Target**: Real PCBs that can be ordered from JLCPCB

## Architecture

```
Claude Desktop ↔ kicad-mcp-server ↔ Python Bridge ↔ KiCad APIs + External APIs
     (stdio)       (TypeScript)      (subprocess)
```

The TypeScript MCP server handles tool registration, input validation, and Claude communication. The Python bridge handles all KiCad file manipulation and external API calls. Communication between them is JSON-over-stdin/stdout (one JSON object per line).

## Core Workflow

The server enables this end-to-end flow:

1. **Create project** — Initialize .kicad_pro, .kicad_sch, .kicad_pcb files
2. **Search/source parts** — Find symbols/footprints from KiCad built-in libs, SnapEDA, or LCSC
3. **Build schematic** — Place symbols, wire connections, add power, annotate
4. **Check schematic** — Run ERC (Electrical Rules Check)
5. **Transfer to PCB** — Import netlist from schematic into PCB layout
6. **Layout PCB** — Set board outline, place components, route traces
7. **Check PCB** — Run DRC (Design Rules Check)
8. **Verify manufacturability** — Check all parts available on JLCPCB
9. **Export** — Generate Gerbers, BOM, and pick-and-place files for JLCPCB

---

## Tool Definitions

### Schematic Tools

#### `kicad_create_project`
Create a new KiCad project with schematic, PCB, and project files.

- **Input**: `project_name` (string), `board_width?` (number, mm), `board_height?` (number, mm)
- **Output**: `{ project_path, schematic_path, pcb_path }`
- **What it does**: Creates project directory, writes empty `.kicad_pro`, `.kicad_sch`, and `.kicad_pcb` files
- **Annotations**: readOnly=false, destructive=false, idempotent=false, openWorld=false

#### `kicad_add_symbol`
Add a component symbol to the schematic.

- **Input**: `lib_id` (string, e.g. "Device:R"), `reference` (string, e.g. "R1"), `value` (string, e.g. "10k"), `x` (number, mm), `y` (number, mm), `rotation?` (number, degrees, default 0), `footprint?` (string, e.g. "Resistor_SMD:R_0805_2012Metric")
- **Output**: `{ reference, lib_id, position, uuid }`
- **What it does**: 
  - Looks up the symbol definition from KiCad's built-in symbol libraries
  - Embeds the symbol definition in the schematic's `lib_symbols` section
  - Adds a `symbol` instance at the specified coordinates
  - If footprint is provided, sets the Footprint property
- **Annotations**: readOnly=false, destructive=false, idempotent=false, openWorld=false

#### `kicad_add_wire`
Add a wire connecting two points in the schematic.

- **Input**: `start_x` (number), `start_y` (number), `end_x` (number), `end_y` (number)
- **Output**: `{ start, end, uuid }`
- **What it does**: Adds a `wire` element to the schematic connecting the two coordinate points. Wires create electrical connections when they touch symbol pins.
- **Annotations**: readOnly=false, destructive=false, idempotent=false, openWorld=false

#### `kicad_add_power_symbol`
Add a power symbol (VCC, GND, +3V3, etc.) to the schematic.

- **Input**: `net_name` (string, e.g. "GND", "VCC", "+3V3", "+5V"), `x` (number), `y` (number), `rotation?` (number, default 0)
- **Output**: `{ net_name, position, uuid }`
- **What it does**: Adds a power symbol from the `power` library. These create global net connections.
- **Annotations**: readOnly=false, destructive=false, idempotent=false, openWorld=false

#### `kicad_add_label`
Add a net label to create named connections in the schematic.

- **Input**: `name` (string), `x` (number), `y` (number), `rotation?` (number, default 0), `type` (string, "local" | "global", default "local")
- **Output**: `{ name, type, position, uuid }`
- **What it does**: Adds a `label` or `global_label` to the schematic. All labels/global_labels with the same name are electrically connected.
- **Annotations**: readOnly=false, destructive=false, idempotent=false, openWorld=false

#### `kicad_add_no_connect`
Add a no-connect flag to an unused pin.

- **Input**: `x` (number), `y` (number)
- **Output**: `{ position, uuid }`
- **Annotations**: readOnly=false, destructive=false, idempotent=false, openWorld=false

#### `kicad_get_schematic_info`
Query the current schematic state.

- **Input**: (none)
- **Output**: `{ symbols: [{reference, value, lib_id, position, pins: [{name, number, position}]}], wires: [...], labels: [...], power_symbols: [...] }`
- **What it does**: Parses the .kicad_sch file and returns a structured summary of everything on the schematic.
- **Annotations**: readOnly=true, destructive=false, idempotent=true, openWorld=false

#### `kicad_annotate`
Auto-assign reference designators to unannotated symbols.

- **Input**: (none)
- **Output**: `{ annotations: [{old_ref, new_ref}] }`
- **Annotations**: readOnly=false, destructive=false, idempotent=true, openWorld=false

#### `kicad_run_erc`
Run Electrical Rules Check on the schematic.

- **Input**: (none)
- **Output**: `{ errors: [{type, message, severity, location}], warning_count, error_count }`
- **What it does**: Runs KiCad's ERC via command line: `kicad-cli sch erc --severity-all <schematic_path>`
- **Annotations**: readOnly=true, destructive=false, idempotent=true, openWorld=false

#### `kicad_assign_footprints`
Assign or update footprints on schematic symbols.

- **Input**: `assignments` (array of `{reference: string, footprint: string}`)
- **Output**: `{ updated: [{reference, footprint}] }`
- **Annotations**: readOnly=false, destructive=false, idempotent=true, openWorld=false

### PCB Tools

#### `kicad_update_pcb_from_schematic`
Import/update the PCB netlist from the schematic (equivalent to "Update PCB from Schematic" in KiCad).

- **Input**: (none)
- **Output**: `{ components_added, nets_created, message }`
- **What it does**: Uses `kicad-cli pcb update-from-schematic` or generates a netlist from the schematic and imports it into the PCB. This brings all components and net connections from the schematic into the PCB layout.
- **Annotations**: readOnly=false, destructive=false, idempotent=true, openWorld=false

#### `kicad_set_board_outline`
Define the PCB board shape.

- **Input**: `width` (number, mm), `height` (number, mm), `shape?` ("rectangle" | "rounded_rectangle", default "rectangle"), `corner_radius?` (number, mm)
- **Output**: `{ width, height, shape }`
- **Annotations**: readOnly=false, destructive=false, idempotent=true, openWorld=false

#### `kicad_place_component`
Move a component on the PCB to a specific position.

- **Input**: `reference` (string), `x` (number, mm), `y` (number, mm), `rotation?` (number, degrees), `side?` ("front" | "back", default "front")
- **Output**: `{ reference, position, rotation, side }`
- **Annotations**: readOnly=false, destructive=false, idempotent=true, openWorld=false

#### `kicad_add_trace`
Add a copper trace between two points.

- **Input**: `start_x` (number), `start_y` (number), `end_x` (number), `end_y` (number), `width?` (number, mm, default 0.25), `layer?` ("F.Cu" | "B.Cu", default "F.Cu"), `net_name?` (string)
- **Output**: `{ start, end, width, layer, net_name }`
- **Annotations**: readOnly=false, destructive=false, idempotent=false, openWorld=false

#### `kicad_add_via`
Add a via (connection between copper layers).

- **Input**: `x` (number), `y` (number), `size?` (number, mm, default 0.8), `drill?` (number, mm, default 0.4), `net_name?` (string)
- **Output**: `{ position, size, drill, net_name }`
- **Annotations**: readOnly=false, destructive=false, idempotent=false, openWorld=false

#### `kicad_get_board_info`
Query the current PCB state.

- **Input**: (none)
- **Output**: `{ board_width, board_height, components: [...], nets: [...], track_count, via_count }`
- **Annotations**: readOnly=true, destructive=false, idempotent=true, openWorld=false

#### `kicad_run_drc`
Run Design Rules Check on the PCB.

- **Input**: (none)
- **Output**: `{ errors: [{type, message, severity, location}], warning_count, error_count }`
- **What it does**: Runs `kicad-cli pcb drc --severity-all <pcb_path>`
- **Annotations**: readOnly=true, destructive=false, idempotent=true, openWorld=false

#### `kicad_save`
Save both schematic and PCB files.

- **Input**: (none)
- **Output**: `{ schematic_saved, pcb_saved }`
- **Annotations**: readOnly=false, destructive=false, idempotent=true, openWorld=false

### Part Sourcing Tools

#### `kicad_search_symbol`
Search KiCad's built-in symbol libraries.

- **Input**: `query` (string, e.g. "resistor", "STM32", "LDO"), `limit?` (number, default 20)
- **Output**: `{ results: [{lib_id, name, description, pins: [{name, number, type}]}] }`
- **What it does**: Uses KiCad's Python `SYMBOL_LIB_TABLE` to search installed symbol libraries by name, description, and keywords.
- **Annotations**: readOnly=true, destructive=false, idempotent=true, openWorld=false

#### `kicad_search_footprint`
Search KiCad's built-in footprint libraries.

- **Input**: `query` (string, e.g. "0805", "SOIC-8", "QFP"), `limit?` (number, default 20)
- **Output**: `{ results: [{lib_id, name, description, pads: [{number, type, shape}]}] }`
- **Annotations**: readOnly=true, destructive=false, idempotent=true, openWorld=false

#### `kicad_snapeda_search`
Search SnapEDA/SnapMagic for symbols and footprints not in KiCad's libraries.

- **Input**: `query` (string, part number or description), `limit?` (number, default 10)
- **Output**: `{ results: [{part_number, manufacturer, description, has_symbol, has_footprint, snapeda_url}] }`
- **What it does**: Searches SnapEDA's website (scrape their search page or use their API if key is available). Returns what's available for download.
- **NOTE**: For v1, if no API key available, this can use web scraping of `https://www.snapeda.com/search/?q=<query>&category=All+Categories` to find parts. If a SnapEDA API key is configured, use the API instead.
- **Annotations**: readOnly=true, destructive=false, idempotent=true, openWorld=true

#### `kicad_snapeda_download`
Download a symbol/footprint from SnapEDA and install it into the project's local library.

- **Input**: `part_url` (string, SnapEDA part page URL), `format` ("kicad")
- **Output**: `{ symbol_installed, footprint_installed, lib_id }`
- **What it does**: Downloads the KiCad-format zip from SnapEDA, extracts the .kicad_sym and .kicad_mod files, and installs them into a project-local library that's added to the library tables.
- **Annotations**: readOnly=false, destructive=false, idempotent=true, openWorld=true

### JLCPCB/LCSC Manufacturing Tools

LCSC (the component distributor behind JLCPCB) has an **official API** at `https://ips.lcsc.com/rest/wmsc2agent/`.

All LCSC API calls require authentication:
- `key` — API key (from LCSC developer account)
- `nonce` — 16-character random string
- `timestamp` — Unix timestamp
- `signature` — HMAC signature (see LCSC docs for signing algorithm)

If no LCSC API key is configured, fall back to web searching `https://jlcpcb.com/parts` for availability.

#### `kicad_jlcpcb_search`
Search JLCPCB/LCSC parts catalog.

- **Input**: `query` (string, MPN or keyword), `in_stock_only?` (boolean, default true), `limit?` (number, default 10)
- **Output**: `{ results: [{lcsc_part: string, mpn: string, manufacturer: string, description: string, price: number, stock: number, basic_part: boolean, datasheet_url: string}] }`
- **What it does**: 
  - If LCSC API key configured: calls `GET /rest/wmsc2agent/search/product?keyword=<query>`
  - If no API key: uses web search to find part on JLCPCB/LCSC site
- **Annotations**: readOnly=true, destructive=false, idempotent=true, openWorld=true

#### `kicad_jlcpcb_part_details`
Get detailed info on a specific LCSC part.

- **Input**: `lcsc_part` (string, e.g. "C14867")
- **Output**: `{ lcsc_part, mpn, manufacturer, description, package, price_breaks: [{qty, price}], stock, basic_part, datasheet_url, parameters: {...} }`
- **What it does**: Calls `GET /rest/wmsc2agent/product/info/<lcsc_part>`
- **Annotations**: readOnly=true, destructive=false, idempotent=true, openWorld=true

#### `kicad_jlcpcb_check_bom`
Check all components in the current design against JLCPCB availability.

- **Input**: (none)
- **Output**: `{ components: [{reference, value, footprint, lcsc_part?, status: "available"|"unavailable"|"low_stock"|"not_assigned", stock?, basic_part?}], all_available: boolean }`
- **What it does**: Reads the BOM from the schematic, looks up each part on LCSC, reports availability.
- **Annotations**: readOnly=true, destructive=false, idempotent=true, openWorld=true

#### `kicad_export_jlcpcb`
Generate all files needed for JLCPCB ordering.

- **Input**: (none)
- **Output**: `{ gerber_zip_path, bom_csv_path, cpl_csv_path }`
- **What it does**:
  - Exports Gerbers using `kicad-cli pcb export gerbers` + `kicad-cli pcb export drill`
  - Generates BOM CSV in JLCPCB format (Comment, Designator, Footprint, LCSC Part #)
  - Generates CPL (Component Placement List) CSV in JLCPCB format (Designator, Mid X, Mid Y, Rotation, Layer)
  - Zips Gerber files
- **Annotations**: readOnly=false, destructive=false, idempotent=true, openWorld=false

---

## KiCad .kicad_sch File Format

The schematic file uses S-expression syntax. Here is the structure the Python bridge needs to generate:

```
(kicad_sch
  (version 20231120)
  (generator "kicad-mcp-server")
  (generator_version "1.0")
  (uuid "xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx")

  (paper "A4")

  (title_block
    (title "PROJECT_NAME")
    (date "YYYY-MM-DD")
    (rev "1.0")
  )

  (lib_symbols
    ;; Full symbol definitions for every symbol used in the schematic
    ;; These are copied from the .kicad_sym library files
    (symbol "Device:R"
      (pin_numbers hide)
      (pin_names (offset 0) hide)
      (in_bom yes)
      (on_board yes)
      (property "Reference" "R" (at 2.032 0 90) (effects (font (size 1.27 1.27))))
      (property "Value" "R" (at -1.524 0 90) (effects (font (size 1.27 1.27))))
      (property "Footprint" "" (at -1.778 0 90) (effects (font (size 1.27 1.27)) hide))
      (property "Datasheet" "~" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))
      (symbol "R_0_1"
        (polyline (pts (xy 0 -2.286) (xy 0 -2.54)) (stroke (width 0) (type default)) (fill (type none)))
        (polyline (pts (xy 0 2.286) (xy 0 2.54)) (stroke (width 0) (type default)) (fill (type none)))
        (rectangle (start -1.016 -2.286) (end 1.016 2.286) (stroke (width 0.254) (type default)) (fill (type none)))
      )
      (symbol "R_1_1"
        (pin passive line (at 0 3.81 270) (length 1.27) (name "~" (effects (font (size 1.27 1.27)))) (number "1" (effects (font (size 1.27 1.27)))))
        (pin passive line (at 0 -3.81 90) (length 1.27) (name "~" (effects (font (size 1.27 1.27)))) (number "2" (effects (font (size 1.27 1.27)))))
      )
    )
    ;; more symbols...
  )

  ;; Symbol instances on the schematic
  (symbol
    (lib_id "Device:R")
    (at 100 50 0)
    (unit 1)
    (exclude_from_sim no)
    (in_bom yes)
    (on_board yes)
    (dnp no)
    (uuid "xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx")
    (property "Reference" "R1" (at 102 50 0) (effects (font (size 1.27 1.27)) (justify left)))
    (property "Value" "10k" (at 102 52 0) (effects (font (size 1.27 1.27)) (justify left)))
    (property "Footprint" "Resistor_SMD:R_0805_2012Metric" (at 98.222 50 90) (effects (font (size 1.27 1.27)) hide))
    (property "Datasheet" "~" (at 100 50 0) (effects (font (size 1.27 1.27)) hide))
    (pin "1" (uuid "pin-uuid-1"))
    (pin "2" (uuid "pin-uuid-2"))
    (instances
      (project "PROJECT_NAME"
        (path "/root-uuid" (reference "R1") (unit 1))
      )
    )
  )

  ;; Wires
  (wire
    (pts (xy 100 46.19) (xy 100 40))
    (stroke (width 0) (type default))
    (uuid "wire-uuid")
  )

  ;; Labels
  (label "NET_NAME"
    (at 100 40 0)
    (effects (font (size 1.27 1.27)) (justify left bottom))
    (uuid "label-uuid")
  )

  ;; Global labels
  (global_label "VCC"
    (shape input)
    (at 100 30 0)
    (effects (font (size 1.27 1.27)) (justify left))
    (uuid "glabel-uuid")
    (property "Intersheet References" "${INTERSHEET_REFS}" (at 0 0 0) (effects (font (size 1.27 1.27)) hide))
  )

  ;; Power symbols
  (symbol
    (lib_id "power:GND")
    (at 100 60 0)
    (unit 1)
    (exclude_from_sim no)
    (in_bom yes)
    (on_board yes)
    (dnp no)
    (uuid "power-uuid")
    (property "Reference" "#PWR01" (at 100 66 0) (effects (font (size 1.27 1.27)) hide))
    (property "Value" "GND" (at 100 63 0) (effects (font (size 1.27 1.27))))
    (pin "1" (uuid "power-pin-uuid"))
    (instances
      (project "PROJECT_NAME"
        (path "/root-uuid" (reference "#PWR01") (unit 1))
      )
    )
  )

  ;; No connects
  (no_connect (at 120 50) (uuid "nc-uuid"))

  ;; Sheet instances (required)
  (sheet_instances
    (path "/" (page "1"))
  )
)
```

### Critical Notes on .kicad_sch Format

1. **UUIDs**: Every element needs a unique UUID (use Python's `uuid.uuid4()`)
2. **lib_symbols section**: Must contain the FULL symbol definition for every symbol used. These are copied from KiCad's `.kicad_sym` library files located in `C:\Program Files\KiCad\9.0\share\kicad\symbols\`
3. **Pin positions**: Symbol pins have positions relative to the symbol origin. The absolute pin position on the schematic = symbol position + pin offset (accounting for rotation). Wire endpoints must land exactly on pin positions for connections to work.
4. **Units**: Schematic coordinates are in mm. Symbol pin offsets are also in mm (KiCad 6+ uses mm, not mils).
5. **Power symbols**: These are regular symbols from the `power` library, but their reference starts with `#PWR` and they have a special pin type.
6. **sheet_instances**: Required at the end of the file, even for single-sheet designs.
7. **Rotation**: 0 = default, 90 = 90° CCW, 180, 270

### Reading Symbol Libraries

The Python bridge needs to read `.kicad_sym` files from KiCad's symbol library directory:
- **Path**: `C:\Program Files\KiCad\9.0\share\kicad\symbols\`
- **Files**: `Device.kicad_sym`, `power.kicad_sym`, `Connector.kicad_sym`, etc.
- **Format**: S-expression, same syntax as schematic files
- Each file contains multiple symbol definitions

To add a symbol to the schematic:
1. Read the `.kicad_sym` file for the library (e.g., `Device.kicad_sym` for `Device:R`)
2. Find the symbol definition
3. Copy it into the schematic's `lib_symbols` section
4. Create a symbol instance in the schematic body

### Reading Footprint Libraries

Footprint libraries are directories of `.kicad_mod` files:
- **Path**: `C:\Program Files\KiCad\9.0\share\kicad\footprints\`
- **Structure**: `Resistor_SMD.pretty\R_0805_2012Metric.kicad_mod`

---

## Python Bridge Design

The Python bridge (`bridge.py`) is a long-running subprocess that:
- Reads JSON commands from stdin (one per line)
- Writes JSON responses to stdout (one per line)  
- Logs to stderr (NEVER stdout)

### Key Python Libraries/Approaches

1. **File I/O for .kicad_sch**: Parse and generate S-expressions using a custom parser (the format is straightforward). Don't use pcbnew for schematic manipulation — it doesn't support schematics well.

2. **pcbnew for .kicad_pcb**: Use KiCad's pcbnew Python API for PCB operations (component placement, traces, DRC).

3. **subprocess for kicad-cli**: Use KiCad 9's command-line tool for:
   - `kicad-cli sch erc` — Run ERC
   - `kicad-cli pcb drc` — Run DRC  
   - `kicad-cli pcb export gerbers` — Export Gerbers
   - `kicad-cli pcb export drill` — Export drill files
   - `kicad-cli sch export netlist` — Export netlist
   - KiCad CLI path: `C:\Program Files\KiCad\9.0\bin\kicad-cli.exe`

4. **requests for external APIs**: For SnapEDA scraping and LCSC API calls.

### S-Expression Parser

Need a simple parser that can:
- Read `.kicad_sym` files to extract symbol definitions
- Read `.kicad_sch` files to query schematic state
- Write `.kicad_sch` files with proper formatting
- Handle nested parentheses, quoted strings, and numbers

A basic recursive descent parser works well here. There are also Python libraries like `sexpdata` that can help.

### State Management

The bridge maintains state:
- `current_project_path` — Path to the current project directory
- `current_schematic` — Parsed schematic data structure (in memory)
- `current_board` — pcbnew BOARD object (in memory)
- `symbol_lib_cache` — Cache of parsed symbol libraries (avoid re-reading files)

---

## TypeScript MCP Server

### Project Structure

```
kicad-mcp-server/
├── package.json
├── tsconfig.json
├── README.md
├── .gitignore
├── src/
│   ├── index.ts              # MCP server entry, stdio transport
│   ├── types.ts              # TypeScript interfaces
│   ├── constants.ts          # Config loader, paths
│   ├── tools/
│   │   ├── schematic.ts      # Schematic tools
│   │   ├── pcb.ts            # PCB layout tools
│   │   ├── library.ts        # Part search tools (KiCad + SnapEDA)
│   │   ├── manufacturing.ts  # JLCPCB/LCSC tools
│   │   └── project.ts        # Project management + preview tools
│   ├── kicad/
│   │   ├── bridge.ts         # Python subprocess manager
│   │   └── bridge.py         # Python KiCad handler (copied to dist/ on build)
│   └── schemas/
│       └── tools.ts          # Zod validation schemas
├── dist/                      # Built JS + bridge.py copy
└── config/
    └── config.json
```

### Config Format

```json
{
  "kicad_python_path": "C:\\Program Files\\KiCad\\9.0\\bin\\python.exe",
  "kicad_cli_path": "C:\\Program Files\\KiCad\\9.0\\bin\\kicad-cli.exe",
  "kicad_symbols_path": "C:\\Program Files\\KiCad\\9.0\\share\\kicad\\symbols",
  "kicad_footprints_path": "C:\\Program Files\\KiCad\\9.0\\share\\kicad\\footprints",
  "projects_dir": "C:\\Users\\axbre\\OneDrive\\Documents\\KiCad\\9.0",
  "use_ipc_api": true,
  "default_board_width": 100,
  "default_board_height": 80,
  "snapeda_api_key": "",
  "lcsc_api_key": "",
  "lcsc_api_secret": ""
}
```

### Claude Desktop Config

`%APPDATA%\Claude\claude_desktop_config.json`:
```json
{
  "mcpServers": {
    "kicad": {
      "command": "node",
      "args": ["C:\\Users\\axbre\\kicad-mcp-server-2\\dist\\index.js"],
      "env": {
        "KICAD_CONFIG_PATH": "C:\\Users\\axbre\\kicad-mcp-server-2\\config\\config.json"
      }
    }
  }
}
```

### Dependencies

```json
{
  "dependencies": {
    "@modelcontextprotocol/sdk": "^1.12.1",
    "zod": "^3.24.4"
  },
  "devDependencies": {
    "@types/node": "^22.15.3",
    "typescript": "^5.8.3"
  }
}
```

### MCP Response Format

**Success (text):**
```json
{ "content": [{"type": "text", "text": "{...JSON result...}"}] }
```

**Success (image):**
```json
{
  "content": [
    {"type": "image", "data": "<base64 PNG>", "mimeType": "image/png"},
    {"type": "text", "text": "Description of what's shown"}
  ]
}
```

**Error:**
```json
{ "isError": true, "content": [{"type": "text", "text": "Error: ..."}] }
```

---

## External API Details

### LCSC Official API

Base URL: `https://ips.lcsc.com`

**Authentication**: Every request needs query params:
- `key` — API key
- `nonce` — 16-char random string
- `timestamp` — Current Unix timestamp (seconds)
- `signature` — HMAC-SHA256 signature

**Key Endpoints:**
- `GET /rest/wmsc2agent/search/product` — Search by keyword/MPN
- `GET /rest/wmsc2agent/product/info/{product_number}` — Part details, pricing, stock
- `GET /rest/wmsc2agent/category` — Category tree

**Fallback (no API key):** Web search `jlcpcb.com/parts` for availability.

### SnapEDA

No public self-serve API — requires contacting SnapEDA for access.
- **v1 approach:** Web scraping `https://www.snapeda.com/search/?q=<query>`
- **Future:** Use API if user provides key in config

---

## JLCPCB Export Format

### BOM CSV
```csv
Comment,Designator,Footprint,LCSC Part #
10k,R1 R2 R3,0805,C17414
100nF,C1 C2,0805,C49678
STM32F103C8T6,U1,LQFP-48,C8734
```

**Note:** The "LCSC Part #" column is populated from the custom `LCSC` property on each schematic symbol. Without the `properties` parameter on `kicad_add_symbol`, this column will be empty and JLCPCB assembly won't work.

### CPL (Component Placement List) CSV
```csv
Designator,Mid X,Mid Y,Rotation,Layer
R1,50.000,40.000,0,top
C1,55.000,40.000,90,top
U1,50.000,50.000,0,top
```

### Gerber Files
Standard Gerber RS-274X format via `kicad-cli pcb export gerbers` + `kicad-cli pcb export drill`. JLCPCB expects them zipped.

---

## IPC API Details (KiCad 9 Live Editing)

### What It Is
KiCad 9 introduced an IPC API for external control of running KiCad instances. This allows the MCP server to move components, add traces, and modify the PCB **while the user watches in KiCad's GUI**.

### Limitations
- **PCB editor only** — schematics are NOT supported via IPC API in KiCad 9
- Requires the user to enable the API: KiCad → Preferences → Plugins → enable API server
- Named pipe on Windows: `\\.\pipe\kicad\api.sock` (or `api-<PID>.sock` for multiple instances)
- Only controls the PCB editor (`pcbnew`), not the schematic editor

### Setup Steps
1. User enables API in KiCad preferences
2. KiCad creates named pipe endpoint
3. MCP server `pip install kicad-python` in KiCad's Python environment
4. Config: `"use_ipc_api": true`
5. `kicad_open_project` launches KiCad + connects automatically

### Workflow
1. Claude creates schematic (file writing, no IPC needed)
2. Claude calls `kicad_open_project` → launches KiCad + pcbnew
3. Bridge waits, connects via `kicad-python`
4. Claude places components, routes traces → user sees changes live
5. No preview tool needed for PCB — user watches in real time

---

## Future Enhancements (Post-v2)

### `kicad_set_board_stackup`
For 4-layer and 6-layer boards. KiCad defaults to 2-layer. Add when targeting complex designs.
- **Input**: `layer_count` (2, 4, 6), `stackup_type?` (e.g., "JLC04161H-7628" for JLCPCB's standard 4-layer)
- Modifies `.kicad_pcb` `(setup (stackup ...))` section

### `kicad_set_design_rules`
JLCPCB has specific limits (0.127mm min trace, etc.). Add to enforce before routing.
- **Input**: `min_track_width` (mm), `min_clearance` (mm), `min_via_size` (mm)

### `kicad_get_net_classes`
Query net classes and their settings so Claude routes power nets at wider widths automatically.

### `kicad_update_symbol_fields`
Batch-update properties (LCSC, Manufacturer, etc.) on existing symbols without re-placing them.

---

## Implementation Priority

### Phase 1 — Core Schematic (Build First)
1. `kicad_create_project`
2. `kicad_add_symbol` (with library lookup, pin position return, custom properties, UUID preservation)
3. `kicad_add_wire` (with orthogonal validation)
4. `kicad_connect_pins` ← HIGH PRIORITY
5. `kicad_add_power_symbol`
6. `kicad_preview_schematic` ← HIGH PRIORITY (SVG→PNG via cairosvg)
7. `kicad_get_schematic_info`
8. `kicad_save`
9. `kicad_search_symbol` (with startup indexing)
10. `kicad_search_footprint`

### Phase 2 — PCB Layout + Live Editing
11. `kicad_assign_footprints`
12. `kicad_run_erc`
13. `kicad_open_project` (launch KiCad + IPC connect)
14. `kicad_update_pcb_from_schematic`
15. `kicad_set_board_outline`
16. `kicad_place_component` (IPC mode + file mode)
17. `kicad_add_trace` (IPC mode + file mode)
18. `kicad_add_via`
19. `kicad_get_board_info`
20. `kicad_preview_pcb`
21. `kicad_ipc_status`

### Phase 3 — Manufacturing
22. `kicad_run_drc`
23. `kicad_jlcpcb_search`
24. `kicad_jlcpcb_part_details`
25. `kicad_jlcpcb_check_bom`
26. `kicad_export_jlcpcb`

### Phase 4 — External Sourcing + Extras
27. `kicad_snapeda_search`
28. `kicad_snapeda_download`
29. `kicad_add_label`
30. `kicad_add_no_connect`
31. `kicad_annotate`

---

## Testing Checklist

1. ✅ `npm run build` succeeds with no TypeScript errors
2. ✅ `node dist/index.js` starts and connects via stdio
3. ✅ Create project → .kicad_sch opens correctly in KiCad
4. ✅ Add symbols → `kicad_add_symbol` returns pin positions, symbols show in KiCad
5. ✅ `kicad_connect_pins` → generates L-shaped orthogonal wires
6. ✅ `kicad_preview_schematic` → PNG image appears in Claude Desktop chat
7. □ Re-add symbol with same reference → preserves UUID
8. □ Custom properties (LCSC) → appear in symbol properties in KiCad
9. □ ERC results match KiCad's own ERC
10. □ Update PCB from Schematic → components appear in PCB editor
11. □ `kicad_open_project` → launches KiCad, connects IPC
12. □ `kicad_place_component` → component moves in live KiCad window
13. □ `kicad_add_trace` → trace appears in live KiCad window
14. □ `kicad_export_jlcpcb` → produces valid Gerber zip, BOM CSV with LCSC numbers, CPL CSV

---

## Notes

- The existing v1 code is in `C:\Users\axbre\kicad-mcp-server-2\` — use as reference for TypeScript MCP structure and Python bridge pattern
- The `kicad-skip` Python library (`pip install kicad-skip`) is another option for .kicad_sch parsing, but `sexpdata` is more general-purpose and battle-tested
- KiCad 9's IPC API only supports PCB editing — schematic editing must remain file-based for now
- The biggest challenge is correctly reading symbol definitions from .kicad_sym library files and embedding them in the schematic. Get this right first.
│   │   └── project.ts        # Project management tools
│   ├── kicad/
│   │   ├── bridge.ts         # Python subprocess manager
│   │   └── bridge.py         # Python KiCad handler (THE BIG FILE)
│   └── schemas/
│       └── tools.ts          # Zod validation schemas
├── dist/                     # Built JS
└── config/
    └── config.example.json
```

### Config Format

```json
{
  "kicad_python_path": "C:\\Program Files\\KiCad\\9.0\\bin\\python.exe",
  "kicad_cli_path": "C:\\Program Files\\KiCad\\9.0\\bin\\kicad-cli.exe",
  "kicad_symbols_path": "C:\\Program Files\\KiCad\\9.0\\share\\kicad\\symbols",
  "kicad_footprints_path": "C:\\Program Files\\KiCad\\9.0\\share\\kicad\\footprints",
  "projects_dir": "C:\\Users\\axbre\\OneDrive\\Documents\\KiCad\\9.0",
  "default_board_width": 100,
  "default_board_height": 80,
  "snapeda_api_key": "",
  "lcsc_api_key": "",
  "lcsc_api_secret": ""
}
```

### Dependencies

```json
{
  "dependencies": {
    "@modelcontextprotocol/sdk": "^1.12.1",
    "zod": "^3.24.4"
  },
  "devDependencies": {
    "@types/node": "^22.15.3",
    "typescript": "^5.8.3"
  }
}
```

### MCP Best Practices

- Use `server.registerTool()` for all tools (NOT `server.tool()`)
- Zod schemas with `.strict()` for all inputs
- Tool names: `kicad_{action}_{resource}` format
- Include all annotations: readOnlyHint, destructiveHint, idempotentHint, openWorldHint
- Comprehensive tool descriptions with examples
- Return `{ content: [{type: "text", text: JSON.stringify(result)}], structuredContent: result }`
- Errors: `{ isError: true, content: [{type: "text", text: "Error: ..."}] }`

---

## External API Details

### LCSC Official API

Base URL: `https://ips.lcsc.com`

**Authentication**: Every request needs query params:
- `key` — API key
- `nonce` — 16-char random string
- `timestamp` — Current Unix timestamp (seconds)
- `signature` — HMAC-SHA256 signature

**Key Endpoints**:

1. **Search**: `GET /rest/wmsc2agent/search/product`
   - Params: `keyword`, `current_page`, `page_size`, `is_available`, `match_type` (exact/fuzzy)
   - Returns: list of matching parts with pricing and stock

2. **Part Details**: `GET /rest/wmsc2agent/product/info/{product_number}`
   - Returns: full part info including parameters, pricing, datasheet

3. **Categories**: `GET /rest/wmsc2agent/category`
   - Returns: full category tree

**Fallback (no API key)**: Use web search to query `jlcpcb.com/parts` or `lcsc.com` for part availability.

### SnapEDA

SnapEDA's API requires contacting them for access. For v1, implement web scraping:

1. Search: Scrape `https://www.snapeda.com/search/?q=<query>&category=All+Categories`
2. Download: Each part page has a download button that provides a .zip file containing KiCad-format files

If the user configures an API key later, the tool should support both approaches.

---

## JLCPCB Export Format

### BOM CSV
```csv
Comment,Designator,Footprint,LCSC Part #
10k,R1 R2 R3,0805,C17414
100nF,C1 C2,0805,C49678
STM32F103C8T6,U1,LQFP-48,C8734
```

### CPL (Component Placement List) CSV  
```csv
Designator,Mid X,Mid Y,Rotation,Layer
R1,50.000,40.000,0,top
C1,55.000,40.000,90,top
U1,50.000,50.000,0,top
```

### Gerber Files
Standard Gerber RS-274X format. KiCad CLI exports these. JLCPCB expects them in a zip file.

---

## Implementation Priority

### Phase 1 (Core — Build First)
1. `kicad_create_project`
2. `kicad_add_symbol` (with reading from KiCad's built-in libraries)
3. `kicad_add_wire`
4. `kicad_add_power_symbol`
5. `kicad_get_schematic_info`
6. `kicad_save`
7. `kicad_search_symbol`
8. `kicad_search_footprint`

### Phase 2 (PCB Handoff)
9. `kicad_assign_footprints`
10. `kicad_run_erc`
11. `kicad_update_pcb_from_schematic`
12. `kicad_set_board_outline`
13. `kicad_place_component`
14. `kicad_add_trace`
15. `kicad_get_board_info`

### Phase 3 (Manufacturing)
16. `kicad_run_drc`
17. `kicad_jlcpcb_search`
18. `kicad_jlcpcb_part_details`
19. `kicad_jlcpcb_check_bom`
20. `kicad_export_jlcpcb`

### Phase 4 (Part Sourcing)
21. `kicad_snapeda_search`
22. `kicad_snapeda_download`
23. `kicad_add_label`
24. `kicad_add_no_connect`
25. `kicad_add_via`
26. `kicad_annotate`

---

## Testing

After building, verify:
1. `npm run build` succeeds with no TypeScript errors
2. `node dist/index.js` starts and connects via stdio
3. Can create a project and .kicad_sch file opens in KiCad
4. Can add symbols — they show up correctly in KiCad's schematic editor
5. Can add wires — connections are electrically valid
6. Can run ERC — results match KiCad's own ERC
7. Can transfer schematic to PCB — components appear in PCB editor
8. Generated files are valid KiCad 9 format

## Notes

- The existing v1 code is in `C:\Users\axbre\kicad-mcp-server-2\` — can be used as reference for the TypeScript MCP structure and Python bridge pattern, but the schematic generation is entirely new.
- The `kicad-skip` Python library (pip install kicad-skip) could be useful for parsing/manipulating .kicad_sch files instead of writing a custom S-expression parser from scratch.
- KiCad 9's `kicad-cli` is very powerful and should be used wherever possible for operations like ERC, DRC, and exports.
- The biggest challenge is correctly reading symbol definitions from .kicad_sym library files and embedding them in the schematic. Get this right first.