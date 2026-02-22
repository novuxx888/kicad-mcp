# KiCad MCP Server v2

## ⚠️ CRITICAL RULES FOR AI AGENTS (Claude Desktop, etc.)

### NEVER re-call `kicad_create_project` for a project that already exists
`kicad_create_project` **overwrites** the `.kicad_sch`, `.kicad_pcb`, and `.kicad_pro` files with blank templates. If you call it on an existing project, **all schematic and PCB work is destroyed**. There is no undo.

- Call `kicad_create_project` **exactly once** at the start of a new design.
- If you need to check the current state, use `kicad_get_schematic_info` or `kicad_get_board_info` — these are read-only.
- If you think you "lost context" or need to "refresh", you have NOT lost anything. The bridge process is stateful — it remembers the active project for the entire MCP session. Just continue calling tools (`kicad_add_symbol`, `kicad_connect_pins`, etc.) without recreating the project.
- If a tool returns an error, **read the error message** and fix the issue. Do NOT start over by recreating the project.

### The bridge is session-persistent
The Python bridge subprocess runs for the lifetime of the MCP connection. It holds:
- The active project path (set by `kicad_create_project` or inferred from the last operation)
- The loaded schematic and PCB data in memory
- The IPC connection to KiCad (if established via `kicad_open_pcb_editor`)

None of this is lost between tool calls. Every tool call within the same session shares state. You do not need to "re-initialize" anything.

### Do NOT repeat completed steps
If you've already added symbols, wires, footprints, etc. — they are saved in the `.kicad_sch` file on disk. Calling `kicad_get_schematic_info` will confirm what's there. Do not re-add components that already exist (the bridge will update them in place if the reference matches, but this wastes time and can cause confusion).

### When IPC connection fails — DO NOT panic, DO NOT recreate the project
If `kicad_open_pcb_editor` returns `ipc_connected: false`, this is **normal** and **recoverable**:

1. **Tell the user** to enable the KiCad API: go to **KiCad > Preferences > Preferences > Plugins > ✅ Enable KiCad API**, click OK, then **restart KiCad** (close and reopen it).
2. **Wait for the user** to confirm they've done this.
3. **Call `kicad_open_pcb_editor` again** — this will launch pcbnew and retry the IPC connection. It will NOT lose any data.
4. **Check `kicad_ipc_status`** to verify `ipc_connected: true`.

**What NOT to do when IPC fails:**
- ❌ Do NOT call `kicad_create_project` — this destroys all work
- ❌ Do NOT skip PCB steps — just ask the user to fix KiCad settings and retry
- ❌ Do NOT assume the session is broken — it's not, only the IPC link needs setup
- ❌ Do NOT fall back to file-based mode silently — tell the user IPC is needed for live editing

**Common IPC errors and what they mean:**
- `"no handler available for Ping"` → KiCad API is NOT enabled. User must enable it in Preferences and restart KiCad.
- `"Connection refused"` → pcbnew is not running yet. Call `kicad_open_pcb_editor` to launch it.
- `"Socket not found"` → No IPC socket exists. KiCad API is not enabled at all.

The bridge auto-retries IPC on every PCB tool call, so once the user fixes KiCad settings, the next tool call will connect automatically.

---

## Architecture Overview

TypeScript MCP server (`src/index.ts`) communicates with a Python bridge (`src/kicad/bridge.py`) via **JSON-over-stdin/stdout** (one JSON object per line). All logging goes to **stderr only** — stdout is exclusively for the JSON protocol.

```
Claude Desktop ↔ MCP SDK (stdio) ↔ index.ts ↔ bridge.ts (spawn) ↔ bridge.py
                                                                     ↕
                                                              KiCad files (.kicad_sch, .kicad_pcb)
                                                              kicad-cli (ERC, DRC, export, preview)
                                                              kipy IPC API (live PCB editing)
```

### Communication Protocol

- **bridge.ts** spawns `bridge.py` as a child process using KiCad's bundled Python
- Commands: `{"id": N, "method": "tool_name", "params": {...}}`
- Responses: `{"id": N, "result": {...}}` or `{"id": N, "error": {"code": -1, "message": "..."}}`
- Config is passed as a JSON string in `sys.argv[1]`
- Timeout: 120 seconds per command (allows for initial symbol indexing)

### File Structure

```
src/
  index.ts              — Entry point, creates McpServer, registers all tool groups
  types.ts              — TypeScript interfaces (KicadConfig, BridgeCommand, BridgeResponse, etc.)
  constants.ts          — Default config, timeout, PCB layer constants
  kicad/
    bridge.ts           — KicadBridge class: spawns Python, sends/receives JSON
    bridge.py           — Python bridge: S-expr parser, all managers, all handlers, main loop
  schemas/
    tools.ts            — Zod schemas for all 39 tool inputs
  tools/
    project.ts          — create_project, save, preview_schematic, preview_pcb
    schematic.ts        — add_symbol, add_wire, connect_pins, add_power_symbol, add_label,
                          add_no_connect, get_schematic_info, annotate, run_erc, assign_footprints
    pcb.ts              — update_pcb_from_schematic, set_board_outline, place_component,
                          add_trace, add_via, get_board_info, run_drc, ipc_status,
                          open_project, open_pcb_editor, add_zone, add_text,
                          add_graphic, delete_items, get_pads, refill_zones, set_layer_count
    library.ts          — search_symbol, search_footprint, snapeda_search, snapeda_download
    manufacturing.ts    — jlcpcb_search, jlcpcb_part_details, jlcpcb_check_bom, export_jlcpcb
    component.ts        — Empty stub (v1 compat)
    routing.ts          — Empty stub (v1 compat)
    export.ts           — Empty stub (v1 compat)
config/
  config.json           — Active config (paths, API keys, use_ipc_api)
  config.example.json   — Example config for new users
test/
  test_bridge.py        — End-to-end test (21 tests): schematic → PCB workflow, file-based
  test_ipc.py           — IPC API test (19 tests): requires running KiCad with IPC enabled
```

### Python Bridge Classes (bridge.py)

- **`SymbolLibrary`** — Loads `.kicad_sym` files, extracts symbols/pins, builds search index
- **`FootprintLibrary`** — Searches `.pretty` dirs for footprints
- **`SchematicManager`** — Creates/loads/modifies `.kicad_sch` files via S-expression tree
- **`PcbManager`** — Creates/loads/modifies `.kicad_pcb` files (uses pcbnew if available, else S-expr)
- **`IpcPcbManager`** — Live PCB editing via kipy IPC API (connects to running KiCad 9)
- **`KicadCli`** — Runs kicad-cli for ERC, DRC, export, preview
- **`LcscClient`** / **`SnapedaClient`** — External API clients for part search
- **`KicadBridge`** — Main handler class, dispatches commands to the above

## Key Paths (Windows)

- KiCad Python: `C:\Program Files\KiCad\9.0\bin\python.exe`
- KiCad CLI: `C:\Program Files\KiCad\9.0\bin\kicad-cli.exe`
- Symbol libraries: `C:\Program Files\KiCad\9.0\share\kicad\symbols\` (223 libs, ~22K symbols)
- Footprint libraries: `C:\Program Files\KiCad\9.0\share\kicad\footprints\`
- Projects directory: `C:\Users\axbre\OneDrive\Documents\KiCad\9.0`

## Build & Run

```bash
npm run build          # tsc + copies bridge.py to dist/kicad/
npm start              # node dist/index.js (stdio MCP transport)
```

Build copies `src/kicad/bridge.py` → `dist/kicad/bridge.py`. The TS side looks for bridge.py in `dist/kicad/` first, then falls back to `src/kicad/`.

## Testing

Run the file-based test suite (no KiCad needed):
```bash
"C:\Program Files\KiCad\9.0\bin\python.exe" test/test_bridge.py
```

Run IPC tests (requires KiCad running with IPC API enabled and a PCB open):
```bash
"C:\Program Files\KiCad\9.0\bin\python.exe" test/test_ipc.py
```

Or test the bridge manually by piping JSON to stdin:
```bash
echo '{"id":1,"method":"create_project","params":{"project_name":"test"}}' | \
  "C:\Program Files\KiCad\9.0\bin\python.exe" src/kicad/bridge.py '{"kicad_symbols_path":"C:\\Program Files\\KiCad\\9.0\\share\\kicad\\symbols","kicad_cli_path":"C:\\Program Files\\KiCad\\9.0\\bin\\kicad-cli.exe","projects_dir":"C:\\Users\\axbre\\OneDrive\\Documents\\KiCad\\9.0","kicad_footprints_path":"C:\\Program Files\\KiCad\\9.0\\share\\kicad\\footprints","use_ipc_api":false}'
```

## Verified Working Tools (40/40 tests pass)

**File-based tests** (`test/test_bridge.py` — 21 tests): full schematic → PCB workflow
**IPC tests** (`test/test_ipc.py` — 19 tests): requires KiCad running with IPC API enabled

**Schematic tools:**
- `kicad_create_project` — Creates .kicad_pro, .kicad_sch, .kicad_pcb
- `kicad_add_symbol` — Places symbols with absolute pin positions, UUID preservation on update, custom properties
- `kicad_connect_pins` — Auto-routes orthogonal wires between pins by reference+pin number
- `kicad_add_power_symbol` — Places power symbols (GND, VCC, etc.)
- `kicad_get_schematic_info` — Returns symbols, wires, labels, power_symbols
- `kicad_assign_footprints` — Updates footprint property on schematic symbols
- `kicad_preview_schematic` — SVG export via kicad-cli → cairosvg PNG → base64
- `kicad_run_erc` — Runs ERC via kicad-cli, parses JSON results
- `kicad_save` — Saves schematic and PCB files
- `kicad_add_wire` — Manual wire routing with orthogonal enforcement
- `kicad_add_label` — Net labels (local/global)
- `kicad_add_no_connect` — No-connect flags
- `kicad_open_schematic_editor` — Launches eeschema for live viewing
- `kicad_refresh_schematic` — Refreshes eeschema to show latest edits (kill+relaunch)

**PCB tools (file-based + IPC):**
- `kicad_update_pcb_from_schematic` — Exports netlist, places footprints via pcbnew API, sets up nets
- `kicad_set_board_outline` — Sets board dimensions (file-based or IPC live)
- `kicad_place_component` — Moves components on PCB (IPC or pcbnew)
- `kicad_add_trace` — Draw copper traces (IPC or pcbnew)
- `kicad_add_via` — Add vias (IPC or pcbnew)
- `kicad_get_board_info` — Board dimensions, components, nets, track/via counts
- `kicad_preview_pcb` — Renders 3D view via kicad-cli pcb render
- `kicad_run_drc` — Design rule check via kicad-cli
- `kicad_ipc_status` — Reports kipy/IPC connection status
- `kicad_open_project` — Launch KiCad + connect IPC
- `kicad_open_pcb_editor` — Launch pcbnew + connect IPC

**IPC-only PCB tools (require live KiCad connection):**
- `kicad_add_zone` — Add copper fill zones (ground planes, etc.)
- `kicad_add_text` — Add text to PCB (silkscreen, fab notes)
- `kicad_add_graphic` — Add graphic shapes (line, circle, arc, rectangle)
- `kicad_delete_items` — Delete items by type, reference, or position
- `kicad_get_pads` — Query pad positions and net assignments
- `kicad_refill_zones` — Refill all copper zones
- `kicad_set_layer_count` — Set number of copper layers (2, 4, 6, etc.)

**Library tools:**
- `kicad_search_symbol` — Fast regex-based symbol search (~22K symbols indexed in <1s)
- `kicad_search_footprint` — Searches .pretty footprint directories

## Critical Implementation Details — DO NOT CHANGE

### 1. DLL directory for cairosvg (bridge.py `main()`)
```python
os.add_dll_directory(kicad_bin_dir)  # Required for cairosvg to find cairo-2.dll
os.environ['PATH'] = kicad_bin_dir + os.pathsep + os.environ.get('PATH', '')
```
KiCad ships `cairo-2.dll` in its bin directory. Without `os.add_dll_directory()`, cairosvg will fail to load the Cairo library. This must happen BEFORE any `import cairosvg`.

### 2. SVG → PNG conversion pipeline (KicadCli.export_schematic_png)
```
kicad-cli sch export svg → cairosvg.svg2png(output_width=1024) → base64 encode → image/png
```
MCP image content blocks only support `image/png` and `image/jpeg`, NOT `image/svg+xml`.

### 3. Symbol library indexing (SymbolLibrary.build_index)
Uses regex scanning (not full S-expr parsing) for speed. Indexes ~22K symbols in <1 second. Search is instant after indexing. Index is built at bridge startup.

### 4. Absolute pin position calculation (SchematicManager._calc_absolute_pins)
When placing a symbol, pin positions are rotated and translated to absolute schematic coordinates:
```python
rx = px * cos(rotation) - py * sin(rotation)
ry = px * sin(rotation) + py * cos(rotation)
absolute = (symbol_x + rx, symbol_y + ry)
```

### 5. Orthogonal wire routing (SchematicManager.add_wire / connect_pins)
All wires must be horizontal or vertical. Diagonal paths are auto-routed as L-shaped two-segment paths (horizontal first, then vertical).

### 6. UUID preservation (SchematicManager.add_symbol)
When `add_symbol` is called with a reference that already exists, the symbol is updated in place:
- Symbol UUID is preserved
- Pin UUIDs are preserved (matched by pin number)
- Only generates new UUIDs for truly new symbols or new pins

### 7. JSON-over-stdin/stdout protocol
- stdout: ONLY JSON responses, one per line
- stderr: ALL logging (use `log()` function, never `print()`)
- Violating this breaks the MCP communication

### 8. S-expression parser (sexpdata)
Uses `sexpdata` library with a `_convert_sexp()` wrapper that converts `sexpdata.Symbol` objects to plain Python strings. All existing code uses string comparisons like `if item[0] == 'property'`.

### 9. KiCad 9 format rules
- Version: `20250114`
- Sub-symbols in lib_symbols: NO library prefix (`R_0_1` not `Device:R_0_1`)
- All strings must be quoted
- Effects hide format: `(hide yes)` as sublist
- Derived symbols: follow `(extends "ParentSymbol")` inheritance chain for pins
- ERC JSON: violations under `sheets[].violations`, not top-level

### 10. IPC API routing (_get_pcb_manager)
PCB tools use `_get_pcb_manager()` which returns `IpcPcbManager` if connected, else falls back to `PcbManager`. File-based PcbManager always creates the initial PCB (IpcPcbManager cannot create new files). PCB handlers use `_require_project_or_ipc()` so they work with just an IPC connection (no local project needed).

### 11. Update PCB from schematic (KicadCli.update_pcb_from_schematic)
KiCad 9's kicad-cli does NOT have `pcb update-from-schematic`. Instead:
1. Export netlist: `kicad-cli sch export netlist --format kicadsexpr`
2. Parse netlist to extract components (ref, value, footprint) and nets
3. Load footprints via `pcbnew.PCB_IO_KICAD_SEXPR().FootprintLoad(lib_path, fp_name)`
4. Place on board, assign nets to pads, save via `pcbnew.SaveBoard()`
5. File-based fallback: reads `.kicad_mod` files directly, inserts as S-expr nodes

### 12. IPC GUI refresh workaround (IpcPcbManager._refresh_gui)
KiCad 9's GUI does NOT repaint after IPC API commits. Workaround: call `board.save()` then `board.revert()` after each `push_commit()`. This forces KiCad to reload from disk and repaint. Requires 10s timeout on the KiCad connection (`KiPyKiCad(timeout_ms=10000)`) because revert can be slow.

### 13. kipy field access
`FootprintInstance.reference_field.text` returns a `BoardText` object, NOT a string. Use `.reference_field.text.value` to get the actual string. Same for `.value_field.text.value`. kipy has `from_mm()` (mm→nanometers) but NO `to_mm()` — use `IpcPcbManager._to_mm()` (÷ 1,000,000). `Box2` uses `.pos` and `.size` (not `.end`). `shape.bounding_box()` is a method call, not a property.

### 14. kipy Zone creation
Zone outline uses `PolygonWithHoles` → `PolyLine` → `PolyLineNode` (NOT `Vector2`):
```python
from kipy.geometry import PolygonWithHoles, PolyLineNode
pwh = PolygonWithHoles()
pl = pwh.outline
pl.append(PolyLineNode.from_xy(from_mm(x), from_mm(y)))
pl.closed = True
zone.outline = pwh
```
Zone uses `zone.layers = [layer_id]` (list), not `zone.layer = layer_id`. Use `zone.clearance` for clearance override.

### 15. kipy BoardText
`BoardText` uses `.value` for text content (not `.text`). Text size via `bt.attributes.size = Vector2(w, h)`. Stroke width via `bt.attributes.stroke_width = from_mm(n)`.

### 16. kipy board-level APIs
- `board.get_pads()` returns all pads (Pad has `.number`, `.position`, `.net`, no `.layers` or `.parent`)
- `board.get_text()` returns `BoardText` objects (separate from `get_shapes()`)
- `board.get_zones()` returns Zone objects
- `board.refill_zones(block=True)` refills all zones (standalone, not inside a commit)
- `board.set_enabled_layers(copper_layer_count, non_copper_layers)` sets layer count
- `board.get_copper_layer_count()` returns current copper layer count
- Footprints do NOT have `get_pads()` — use `board.get_pads()` instead

### 17. Schematic editor live refresh (open_schematic_editor + refresh_schematic)
KiCad 9's IPC API is PCB-only — there is no `get_schematic()` equivalent in kipy. To provide live schematic viewing, `open_schematic_editor` launches eeschema and stores the process handle. `refresh_schematic` is a separate on-demand tool that kills and relaunches eeschema to show the latest file state. It removes the `.kicad_sch.lck` lock file left behind by the killed process and waits 0.5s for file handles to release before relaunching. If the user closes eeschema manually, the refresh reports an error. Refresh is NOT automatic — it must be called explicitly after a batch of edits.

## IPC Connection Guide — How to Connect to KiCad for Live PCB Editing

The IPC API enables live PCB editing — traces, vias, zones, components update in real-time in the KiCad GUI. Without IPC, PCB tools fall back to file-based editing (no live preview).

### Prerequisites
1. **KiCad 9 must have the IPC API Server enabled.** Go to: **KiCad > Preferences > Preferences > Plugins > ✅ Enable KiCad API**, then click OK. This only needs to be done once — the setting persists.
2. **`use_ipc_api: true`** must be set in `config/config.json`. This tells the bridge to attempt IPC connections.

### Connection Flow (Step by Step)

The correct sequence to establish an IPC connection is:

```
1. kicad_create_project  →  Creates .kicad_pro, .kicad_sch, .kicad_pcb files on disk
2. kicad_open_pcb_editor →  Launches pcbnew with the .kicad_pcb file
                             Waits 5 seconds for pcbnew to start
                             Retries IPC connection 3 times (2s backoff)
                             On success: IPC is connected, all PCB tools use live editing
3. kicad_ipc_status      →  (Optional) Verify connection: ipc_connected should be true
4. Now use PCB tools     →  set_board_outline, add_trace, add_via, place_component, etc.
                             All changes appear live in the KiCad GUI
```

**Key points:**
- `kicad_open_pcb_editor` both launches pcbnew AND connects IPC — it's the single tool that sets up the live connection.
- If KiCad is already running with a PCB open, `kicad_open_pcb_editor` will just connect to it (IPC connects to whatever board is currently open).
- The bridge tries IPC at startup too, but if KiCad isn't running yet, it defers until `open_pcb_editor` is called.
- File-based PCB tools (like `update_pcb_from_schematic`) work WITHOUT IPC and should be called BEFORE opening the PCB editor.

### Typical Workflow Order

```
kicad_create_project("my_project")
kicad_add_symbol(...)                    # Schematic editing (file-based, no IPC needed)
kicad_connect_pins(...)
kicad_assign_footprints(...)
kicad_update_pcb_from_schematic()        # File-based — places footprints on PCB file
kicad_open_pcb_editor()                  # ← Launches pcbnew + connects IPC
kicad_set_board_outline(...)             # Live via IPC from here on
kicad_place_component(...)
kicad_add_trace(...)
kicad_add_via(...)
kicad_add_zone(...)
kicad_refill_zones()
```

### Troubleshooting

| Symptom | Cause | Fix |
|---------|-------|-----|
| `ipc_connected: false` | KiCad not running or IPC not enabled | Enable IPC in KiCad Preferences, then call `kicad_open_pcb_editor` |
| `"no handler available for Ping"` | IPC API server not fully enabled | Go to Preferences > Preferences > Plugins > ✅ Enable KiCad API, click OK, restart KiCad |
| `"Failed to connect to KiCad: Connection refused"` | pcbnew not started yet | Call `kicad_open_pcb_editor` — it launches pcbnew and retries IPC |
| `"Socket not found"` | No socket at `%TEMP%\kicad\api.sock` | KiCad IPC API is not enabled — see above |
| PCB tools work but GUI doesn't update | Known KiCad 9 bug | The bridge applies a save+revert workaround automatically |
| `place_component` fails | No footprints on board | Run `kicad_update_pcb_from_schematic` first to place footprints |

### What Works Without IPC (File-Based Fallback)

All schematic tools work without IPC (they edit `.kicad_sch` files directly). For PCB, these tools work file-based: `update_pcb_from_schematic`, `set_board_outline`, `get_board_info`, `run_drc`, `preview_pcb`. Tools that REQUIRE IPC: `add_zone`, `add_text`, `add_graphic`, `delete_items`, `get_pads`, `refill_zones`, `set_layer_count`.

## Known Limitations

### place_component — Requires pcbnew or IPC
Works via IPC API (live KiCad) or pcbnew Python module. Cannot place components in file-based mode without either.

### update_pcb_from_schematic — No net-aware pad assignment in file-based mode
File-based footprint placement (when pcbnew is not available) places footprints but does not assign nets to pads. Net assignment requires the pcbnew API.

## MCP SDK Notes

- Use `server.registerTool()` — NOT the deprecated `server.tool()`
- Tool handlers return `{content: [{type: "text", text: ...}]}` or `{content: [{type: "image", data: ..., mimeType: ...}]}`
- Image content blocks: only `image/png` and `image/jpeg` are supported
