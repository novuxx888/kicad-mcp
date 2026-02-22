# KiCad MCP Server

An MCP (Model Context Protocol) server that lets Claude control KiCad 9 PCB design software. Build production-ready PCBs through natural conversation.

## Architecture

```
Claude Desktop ↔ kicad-mcp-server ↔ Python Bridge ↔ KiCad Python API (pcbnew)
     (stdio)       (TypeScript)      (subprocess)
```

The TypeScript MCP server communicates with Claude via stdio. When tools are called, it sends JSON commands to a long-running Python subprocess that interfaces directly with KiCad's `pcbnew` API, keeping the board object in memory for fast operations.

## Tools

| Tool | Description |
|------|-------------|
| `kicad_create_project` | Initialize a new PCB project with board outline |
| `kicad_add_component` | Place a component footprint on the board |
| `kicad_connect_pins` | Create net connections between component pins |
| `kicad_add_trace` | Add copper traces for physical routing |
| `kicad_get_board_info` | Query current board state (components, nets, tracks) |
| `kicad_save_project` | Save the current design to disk |

## Setup

### Prerequisites

- **Node.js** >= 18
- **KiCad 9.0** installed at default Windows path
- **Claude Desktop** (or any MCP client)

### 1. Install Dependencies

```bash
cd kicad-mcp-server
npm install
```

### 2. Build

```bash
npm run build
```

### 3. Copy Python Bridge

The Python bridge script needs to be accessible from the built output:

```bash
# Windows (PowerShell)
copy src\kicad\bridge.py dist\kicad\bridge.py

# Or on Unix
cp src/kicad/bridge.py dist/kicad/bridge.py
```

### 4. Configure

Copy the example config and edit paths:

```bash
copy config\config.example.json config\config.json
```

Edit `config/config.json`:
```json
{
  "kicad_python_path": "C:\\Program Files\\KiCad\\9.0\\bin\\python.exe",
  "projects_dir": "C:\\Users\\Andrew\\Documents\\KiCad\\Projects",
  "default_board_width": 100,
  "default_board_height": 80
}
```

### 5. Verify KiCad Python

Test that KiCad's Python can import pcbnew:

```bash
"C:\Program Files\KiCad\9.0\bin\python.exe" -c "import pcbnew; print(pcbnew.Version())"
```

### 6. Configure Claude Desktop

Add to your Claude Desktop config (`%APPDATA%\Claude\claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "kicad": {
      "command": "node",
      "args": ["C:\\path\\to\\kicad-mcp-server\\dist\\index.js"],
      "env": {
        "KICAD_CONFIG_PATH": "C:\\path\\to\\kicad-mcp-server\\config\\config.json"
      }
    }
  }
}
```

Restart Claude Desktop after editing.

## Usage Examples

Once configured, you can tell Claude things like:

- *"Create a new PCB project called 'led-blinker' that's 50x40mm"*
- *"Add a 10k resistor R1 at position (25, 20)"*
- *"Connect R1 pin 1 to LED1 pin 2"*
- *"Add a 0.25mm trace from (25, 20) to (35, 20) on the front copper layer"*
- *"Show me what's on the board"*
- *"Save the project"*

## Common Footprints

| Component | Footprint |
|-----------|-----------|
| 0805 Resistor | `Resistor_SMD:R_0805_2012Metric` |
| 0805 Capacitor | `Capacitor_SMD:C_0805_2012Metric` |
| 0805 LED | `LED_SMD:LED_0805_2012Metric` |
| 8-pin SOIC | `Package_SO:SOIC-8_3.9x4.9mm_P1.27mm` |
| 16-pin SOIC | `Package_SO:SOIC-16_3.9x9.9mm_P1.27mm` |
| USB-C | `Connector_USB:USB_C_Receptacle_GCT_USB4105` |
| Pin Header (Nx1) | `Connector_PinHeader_2.54mm:PinHeader_1x{N}_P2.54mm_Vertical` |

## Testing Checklist

- [ ] `npm install` completes without errors
- [ ] `npm run build` compiles with no TypeScript errors
- [ ] `node dist/index.js` starts the server (will wait on stdio)
- [ ] KiCad Python path is valid: `"C:\Program Files\KiCad\9.0\bin\python.exe" -c "import pcbnew"`
- [ ] Claude Desktop shows "kicad" in the MCP tools list
- [ ] Can create a project
- [ ] Can add components
- [ ] Can connect pins
- [ ] Can add traces
- [ ] Can query board info
- [ ] Can save project
- [ ] Saved .kicad_pcb file opens in KiCad

## Troubleshooting

**"Python bridge is not available"**
→ Check `kicad_python_path` in config. Must point to KiCad's bundled Python, not system Python.

**"pcbnew not available" in logs**
→ The bridge runs in stub mode without pcbnew. Ensure you're using KiCad's Python executable.

**"Command timed out"**
→ The Python bridge took >30s. This can happen on first load when KiCad initializes libraries. Try again.

**Server doesn't appear in Claude Desktop**
→ Check the path in `claude_desktop_config.json` is absolute and uses `\\` for Windows paths. Restart Claude Desktop.

## Project Structure

```
kicad-mcp-server/
├── package.json
├── tsconfig.json
├── README.md
├── .gitignore
├── src/
│   ├── index.ts              # MCP server entry point (stdio transport)
│   ├── types.ts              # TypeScript interfaces
│   ├── constants.ts          # Config loader, defaults
│   ├── tools/
│   │   ├── project.ts        # create_project, save_project, get_board_info
│   │   ├── component.ts      # add_component
│   │   ├── routing.ts        # connect_pins, add_trace
│   │   └── export.ts         # Phase 2 placeholder (DRC, Gerbers)
│   ├── kicad/
│   │   ├── bridge.ts         # Python subprocess manager
│   │   └── bridge.py         # KiCad pcbnew API handler
│   └── schemas/
│       └── tools.ts          # Zod validation schemas
├── dist/                     # Built JS (after npm run build)
└── config/
    └── config.example.json
```

## License

MIT
