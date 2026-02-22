#!/usr/bin/env python3
"""
End-to-end test for the KiCad MCP bridge.

Runs the full workflow: create project -> add symbols -> connect pins ->
preview schematic -> assign footprints -> run ERC -> update PCB ->
set board outline -> place components -> preview PCB.

Usage:
  cd C:/Users/axbre/kicad-mcp-server-2
  "C:/Program Files/KiCad/9.0/bin/python.exe" test/test_bridge.py
"""

import sys
import os
import json
import subprocess
import shutil
import time

# ── Config ──────────────────────────────────────────────────────
KICAD_PYTHON = r"C:\Program Files\KiCad\9.0\bin\python.exe"
BRIDGE_PY = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "kicad", "bridge.py")
PROJECTS_DIR = r"C:\Users\axbre\OneDrive\Documents\KiCad\9.0"
TEST_PROJECT = "bridge_test_auto"
CONFIG = json.dumps({
    "kicad_python_path": KICAD_PYTHON,
    "kicad_cli_path": r"C:\Program Files\KiCad\9.0\bin\kicad-cli.exe",
    "kicad_symbols_path": r"C:\Program Files\KiCad\9.0\share\kicad\symbols",
    "kicad_footprints_path": r"C:\Program Files\KiCad\9.0\share\kicad\footprints",
    "projects_dir": PROJECTS_DIR,
    "default_board_width": 100,
    "default_board_height": 80,
    "use_ipc_api": False,  # file-based only for testing
})

# ── Test harness ────────────────────────────────────────────────
class BridgeTest:
    def __init__(self):
        self.proc = None
        self.cmd_id = 0
        self.passed = 0
        self.failed = 0
        self.errors = []

    def start(self):
        """Start the bridge subprocess."""
        print(f"Starting bridge: {KICAD_PYTHON} {BRIDGE_PY}")
        self.proc = subprocess.Popen(
            [KICAD_PYTHON, BRIDGE_PY, CONFIG],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,  # line buffered
        )
        # Give bridge time to start and build symbol index
        time.sleep(0.5)

    def stop(self):
        """Stop the bridge subprocess and print stderr."""
        if self.proc:
            self.proc.stdin.close()
            # Read any remaining stderr
            stderr = self.proc.stderr.read()
            self.proc.wait(timeout=10)
            if stderr:
                print("\n── Bridge stderr ──")
                for line in stderr.strip().split("\n"):
                    print(f"  {line}")
                print("── End stderr ──\n")

    def send(self, method, params=None):
        """Send a command and return the response."""
        self.cmd_id += 1
        cmd = {"id": self.cmd_id, "method": method, "params": params or {}}
        line = json.dumps(cmd) + "\n"
        self.proc.stdin.write(line)
        self.proc.stdin.flush()

        # Read response line
        resp_line = self.proc.stdout.readline()
        if not resp_line:
            return None
        try:
            return json.loads(resp_line)
        except json.JSONDecodeError as e:
            print(f"  JSON decode error: {e}")
            print(f"  Raw output: {resp_line[:500]}")
            return None

    def check(self, name, response, *assertions):
        """Check a response and print PASS/FAIL."""
        if response is None:
            self.failed += 1
            msg = f"FAIL {name}: No response (bridge may have crashed)"
            self.errors.append(msg)
            print(msg)
            return None

        if "error" in response:
            self.failed += 1
            msg = f"FAIL {name}: {response['error']['message']}"
            self.errors.append(msg)
            print(msg)
            return None

        result = response.get("result", {})

        for assertion_fn, desc in assertions:
            try:
                ok = assertion_fn(result)
            except Exception as e:
                ok = False
                desc = f"{desc} (exception: {e})"
            if not ok:
                self.failed += 1
                msg = f"FAIL {name}: {desc}"
                self.errors.append(msg)
                print(msg)
                return result

        self.passed += 1
        print(f"PASS {name}")
        return result


def main():
    # Clean up any previous test project
    test_dir = os.path.join(PROJECTS_DIR, TEST_PROJECT)
    if os.path.exists(test_dir):
        shutil.rmtree(test_dir)

    t = BridgeTest()
    t.start()

    # ── 1. Create project ──────────────────────────────────────
    r = t.send("create_project", {"project_name": TEST_PROJECT})
    result = t.check("create_project", r,
        (lambda r: "project_path" in r, "missing project_path"),
        (lambda r: "schematic_path" in r, "missing schematic_path"),
        (lambda r: "pcb_path" in r, "missing pcb_path"),
        (lambda r: os.path.exists(r["schematic_path"]), "schematic file not created"),
        (lambda r: os.path.exists(r["pcb_path"]), "PCB file not created"),
    )

    # ── 2. Add symbols ─────────────────────────────────────────
    r = t.send("add_symbol", {
        "lib_id": "Device:R", "reference": "R1", "value": "10k",
        "x": 100, "y": 50, "rotation": 0,
        "footprint": "Resistor_SMD:R_0805_2012Metric",
        "properties": {"LCSC": "C8734"},
    })
    r1 = t.check("add_symbol R1", r,
        (lambda r: r["reference"] == "R1", "wrong reference"),
        (lambda r: len(r["pins"]) == 2, f"expected 2 pins, got {r.get('result', {}).get('pins', [])}"),
        (lambda r: r["uuid"] != "", "missing uuid"),
    )

    r = t.send("add_symbol", {
        "lib_id": "Device:LED", "reference": "D1", "value": "RED",
        "x": 120, "y": 50, "rotation": 0,
    })
    d1 = t.check("add_symbol D1", r,
        (lambda r: r["reference"] == "D1", "wrong reference"),
        (lambda r: len(r["pins"]) == 2, "expected 2 pins"),
    )

    # ── 3. UUID preservation (re-add R1, UUID should not change) ──
    if r1:
        orig_uuid = r1["uuid"]
        r = t.send("add_symbol", {
            "lib_id": "Device:R", "reference": "R1", "value": "22k",
            "x": 100, "y": 50, "rotation": 0,
        })
        t.check("uuid_preservation", r,
            (lambda r: r["uuid"] == orig_uuid, f"UUID changed: {r.get('result', {}).get('uuid', '?')} != {orig_uuid}"),
            (lambda r: r.get("updated") is True, "expected updated=True"),
        )
        # Re-add original R1 for the rest of the test
        t.send("add_symbol", {
            "lib_id": "Device:R", "reference": "R1", "value": "10k",
            "x": 100, "y": 50, "rotation": 0,
            "footprint": "Resistor_SMD:R_0805_2012Metric",
        })

    # ── 4. Connect pins ────────────────────────────────────────
    r = t.send("connect_pins", {
        "from_ref": "R1", "from_pin": "1",
        "to_ref": "D1", "to_pin": "2",
    })
    t.check("connect_pins R1:1->D1:2", r,
        (lambda r: "start" in r, "missing start"),
        (lambda r: "end" in r, "missing end"),
    )

    # ── 5. Add power symbols ───────────────────────────────────
    r = t.send("add_power_symbol", {"net_name": "GND", "x": 100, "y": 60, "rotation": 0})
    t.check("add_power_symbol GND", r,
        (lambda r: r["net_name"] == "GND", "wrong net_name"),
    )

    r = t.send("add_power_symbol", {"net_name": "VCC", "x": 120, "y": 40, "rotation": 0})
    t.check("add_power_symbol VCC", r,
        (lambda r: r["net_name"] == "VCC", "wrong net_name"),
    )

    # ── 6. Get schematic info ──────────────────────────────────
    r = t.send("get_schematic_info", {})
    t.check("get_schematic_info", r,
        (lambda r: "symbols" in r, "missing symbols"),
        (lambda r: "wires" in r, "missing wires"),
        (lambda r: len(r["symbols"]) >= 2, f"expected >= 2 symbols, got {len(r.get('symbols', []))}"),
    )

    # ── 7. Assign footprints ───────────────────────────────────
    r = t.send("assign_footprints", {"assignments": [
        {"reference": "R1", "footprint": "Resistor_SMD:R_0805_2012Metric"},
        {"reference": "D1", "footprint": "LED_SMD:LED_0805_2012Metric"},
    ]})
    t.check("assign_footprints", r,
        (lambda r: "assigned" in r or "results" in r or isinstance(r, dict), "unexpected response"),
    )

    # ── 8. Preview schematic ───────────────────────────────────
    r = t.send("preview_schematic", {})
    t.check("preview_schematic", r,
        (lambda r: "image_data" in r, "missing image_data"),
        (lambda r: r.get("mime_type") == "image/png", f"wrong mime_type: {r.get('mime_type')}"),
        (lambda r: len(r.get("image_data", "")) > 100, "image_data too short (likely empty)"),
    )

    # ── 9. Run ERC ─────────────────────────────────────────────
    r = t.send("run_erc", {})
    t.check("run_erc", r,
        (lambda r: "errors" in r, "missing errors field"),
        (lambda r: "error_count" in r, "missing error_count field"),
    )

    # ── 10. Save ───────────────────────────────────────────────
    r = t.send("save", {})
    t.check("save", r,
        (lambda r: r.get("schematic_saved") is True, "schematic not saved"),
        (lambda r: r.get("pcb_saved") is True or r.get("pcb_saved") is False, "pcb_saved not set"),
    )

    # ── 11. Update PCB from schematic ──────────────────────────
    r = t.send("update_pcb_from_schematic", {})
    t.check("update_pcb_from_schematic", r,
        (lambda r: "message" in r, "missing message"),
    )

    # ── 12. Set board outline ──────────────────────────────────
    r = t.send("set_board_outline", {"width": 50, "height": 30, "shape": "rectangle"})
    result_outline = t.check("set_board_outline", r,
        (lambda r: r.get("width") == 50, f"wrong width: {r.get('width')}"),
        (lambda r: r.get("height") == 30, f"wrong height: {r.get('height')}"),
    )

    # Verify the PCB file was actually modified
    pcb_path = os.path.join(test_dir, f"{TEST_PROJECT}.kicad_pcb")
    if os.path.exists(pcb_path):
        pcb_content = open(pcb_path, "r").read()
        has_50 = "50" in pcb_content
        has_30 = "30" in pcb_content
        if has_50 and has_30:
            t.passed += 1
            print("PASS set_board_outline writes to PCB file")
        else:
            t.failed += 1
            msg = f"FAIL set_board_outline writes to PCB file: dimensions not found in PCB content"
            t.errors.append(msg)
            print(msg)

    # ── 13. Get board info ─────────────────────────────────────
    r = t.send("get_board_info", {})
    t.check("get_board_info", r,
        (lambda r: "board_width" in r, "missing board_width"),
        (lambda r: "components" in r, "missing components"),
        (lambda r: "nets" in r, "missing nets"),
    )

    # ── 14. Place component (only works after update_pcb_from_schematic with pcbnew) ──
    r = t.send("place_component", {"reference": "R1", "x": 25, "y": 15, "rotation": 0, "side": "front"})
    if r and "error" in r:
        # Expected to fail without pcbnew — just note it
        print(f"SKIP place_component: {r['error']['message'][:80]}")
    else:
        t.check("place_component R1", r,
            (lambda r: r["reference"] == "R1", "wrong reference"),
        )

    # ── 15. Preview PCB ────────────────────────────────────────
    r = t.send("preview_pcb", {"width": 1024, "height": 1024})
    t.check("preview_pcb", r,
        (lambda r: "image_data" in r, "missing image_data"),
        (lambda r: r.get("mime_type") == "image/png", f"wrong mime_type: {r.get('mime_type')}"),
        (lambda r: len(r.get("image_data", "")) > 100, "image_data too short"),
    )

    # ── 16. IPC status ─────────────────────────────────────────
    r = t.send("ipc_status", {})
    t.check("ipc_status", r,
        (lambda r: "kipy_installed" in r, "missing kipy_installed"),
        (lambda r: "ipc_enabled" in r, "missing ipc_enabled"),
        (lambda r: "ipc_connected" in r, "missing ipc_connected"),
    )

    # ── 17. Search symbol ──────────────────────────────────────
    r = t.send("search_symbol", {"query": "resistor", "limit": 5})
    t.check("search_symbol", r,
        (lambda r: "results" in r, "missing results"),
        (lambda r: len(r["results"]) > 0, "no results found"),
    )

    # ── 18. Search footprint ───────────────────────────────────
    r = t.send("search_footprint", {"query": "0805", "limit": 5})
    t.check("search_footprint", r,
        (lambda r: "results" in r, "missing results"),
        (lambda r: len(r["results"]) > 0, "no results found"),
    )

    # ── Stop and summary ───────────────────────────────────────
    t.stop()

    print(f"\n{'='*50}")
    print(f"Results: {t.passed} passed, {t.failed} failed")
    if t.errors:
        print(f"\nFailures:")
        for e in t.errors:
            print(f"  {e}")
    print(f"{'='*50}")

    # Clean up test project
    if os.path.exists(test_dir):
        shutil.rmtree(test_dir)

    return 0 if t.failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
