#!/usr/bin/env python3
"""
IPC API test suite for the KiCad MCP bridge.

Tests all IPC-based PCB operations against a running KiCad instance.
Requires:
  - KiCad 9 running with IPC API enabled (Preferences > Plugins > Enable KiCad API)
  - (The test will create a project and open the PCB editor automatically)

Usage:
  cd C:/Users/axbre/kicad-mcp-server-2
  "C:/Program Files/KiCad/9.0/bin/python.exe" test/test_ipc.py
"""

import sys
import os
import json
import subprocess
import time

# ── Config ──────────────────────────────────────────────────────
KICAD_PYTHON = r"C:\Program Files\KiCad\9.0\bin\python.exe"
BRIDGE_PY = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src", "kicad", "bridge.py")
PROJECTS_DIR = r"C:\Users\axbre\OneDrive\Documents\KiCad\9.0"
CONFIG = json.dumps({
    "kicad_python_path": KICAD_PYTHON,
    "kicad_cli_path": r"C:\Program Files\KiCad\9.0\bin\kicad-cli.exe",
    "kicad_symbols_path": r"C:\Program Files\KiCad\9.0\share\kicad\symbols",
    "kicad_footprints_path": r"C:\Program Files\KiCad\9.0\share\kicad\footprints",
    "projects_dir": PROJECTS_DIR,
    "default_board_width": 100,
    "default_board_height": 80,
    "use_ipc_api": True,  # Enable IPC for these tests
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
            bufsize=1,
        )
        time.sleep(2)  # Wait for symbol index build + IPC connect

    def stop(self):
        """Stop the bridge subprocess and print stderr."""
        if self.proc:
            self.proc.stdin.close()
            stderr = self.proc.stderr.read()
            self.proc.wait(timeout=15)
            if stderr:
                print("\n── Bridge stderr ──")
                for line in stderr.strip().split("\n")[-30:]:  # Last 30 lines
                    print(f"  {line}")
                print("── End stderr ──\n")

    def send(self, method, params=None):
        """Send a command and return the response."""
        self.cmd_id += 1
        cmd = {"id": self.cmd_id, "method": method, "params": params or {}}
        line = json.dumps(cmd) + "\n"
        self.proc.stdin.write(line)
        self.proc.stdin.flush()

        resp_line = self.proc.stdout.readline()
        if not resp_line:
            raise RuntimeError(f"No response for {method} (bridge may have crashed)")
        return json.loads(resp_line)

    def check(self, name, response, check_fn=None):
        """Check a test result."""
        if 'error' in response:
            self.failed += 1
            self.errors.append(f"{name}: {response['error']['message']}")
            print(f"  FAIL  {name}: {response['error']['message']}")
            return False
        if check_fn:
            try:
                check_fn(response['result'])
                self.passed += 1
                print(f"  PASS  {name}")
                return True
            except AssertionError as e:
                self.failed += 1
                self.errors.append(f"{name}: {e}")
                print(f"  FAIL  {name}: {e}")
                return False
        self.passed += 1
        print(f"  PASS  {name}")
        return True

    def summary(self):
        """Print test summary."""
        total = self.passed + self.failed
        print(f"\n{'='*60}")
        print(f"Results: {self.passed}/{total} passed, {self.failed} failed")
        if self.errors:
            print("\nFailures:")
            for err in self.errors:
                print(f"  - {err}")
        print(f"{'='*60}")
        return self.failed == 0


# ── Tests ──────────────────────────────────────────────────────

def run_tests():
    t = BridgeTest()
    t.start()

    try:
        # ── 0. Setup: Create test project and open PCB editor ──
        print("\n── Setup ──")
        resp = t.send("create_project", {"project_name": "ipc_test_project"})
        if 'error' in resp and 'already exists' not in resp['error'].get('message', ''):
            print(f"  WARN  create_project: {resp['error']['message']}")
        else:
            print(f"  OK    project ready")

        resp = t.send("open_pcb_editor")
        if 'error' in resp:
            print(f"  WARN  open_pcb_editor: {resp['error']['message']}")
            print("  Continuing anyway — KiCad may already be running with a PCB open...")
        else:
            print(f"  OK    PCB editor opened, waiting for IPC...")
            time.sleep(3)  # Give KiCad time to fully start the IPC server

        # ── 1. IPC Status ──
        print("\n── IPC Connection ──")
        resp = t.send("ipc_status")
        t.check("ipc_status", resp, lambda r: (
            assert_(r['kipy_installed'], "kipy not installed"),
            assert_(r['ipc_enabled'], "IPC not enabled"),
            assert_(r['ipc_connected'], "IPC not connected — is KiCad running with IPC enabled?"),
        ))

        # ── 2. Get Board Info ──
        print("\n── Board Info ──")
        resp = t.send("get_board_info")
        t.check("get_board_info", resp, lambda r: (
            assert_('components' in r, "missing 'components'"),
            assert_('nets' in r, "missing 'nets'"),
            assert_(r.get('ipc_mode') == True, "not in IPC mode"),
        ))

        # ── 3. Set Board Outline ──
        print("\n── Board Outline ──")
        resp = t.send("set_board_outline", {"width": 60, "height": 40})
        t.check("set_board_outline", resp, lambda r: (
            assert_(r['width'] == 60, f"width={r['width']}, expected 60"),
            assert_(r['height'] == 40, f"height={r['height']}, expected 40"),
            assert_(r.get('ipc_mode') == True, "not in IPC mode"),
        ))

        # ── 4. Add Trace ──
        print("\n── Add Trace ──")
        resp = t.send("add_trace", {
            "start_x": 10, "start_y": 10,
            "end_x": 30, "end_y": 10,
            "width": 0.25, "layer": "F.Cu",
        })
        t.check("add_trace", resp, lambda r: (
            assert_(r['start']['x'] == 10, "wrong start_x"),
            assert_(r['end']['x'] == 30, "wrong end_x"),
            assert_(r.get('ipc_mode') == True, "not in IPC mode"),
        ))

        # ── 5. Add Via ──
        print("\n── Add Via ──")
        resp = t.send("add_via", {
            "x": 20, "y": 20,
            "size": 0.8, "drill": 0.4,
        })
        t.check("add_via", resp, lambda r: (
            assert_(r['position']['x'] == 20, "wrong x"),
            assert_(r['position']['y'] == 20, "wrong y"),
            assert_(r.get('ipc_mode') == True, "not in IPC mode"),
        ))

        # ── 6. Add Text ──
        print("\n── Add Text ──")
        resp = t.send("add_text", {
            "text": "IPC Test",
            "x": 5, "y": 5,
            "layer": "F.SilkS",
            "size": 1.5,
        })
        t.check("add_text", resp, lambda r: (
            assert_(r['text'] == "IPC Test", f"text={r['text']}"),
            assert_(r.get('ipc_mode') == True, "not in IPC mode"),
        ))

        # ── 7. Add Graphic - Line ──
        print("\n── Add Graphics ──")
        resp = t.send("add_graphic", {
            "shape": "line",
            "layer": "F.SilkS",
            "width": 0.15,
            "start_x": 5, "start_y": 30,
            "end_x": 55, "end_y": 30,
        })
        t.check("add_graphic_line", resp, lambda r: (
            assert_(r['shape'] == 'line', f"shape={r['shape']}"),
            assert_(r.get('ipc_mode') == True, "not in IPC mode"),
        ))

        # ── 8. Add Graphic - Circle ──
        resp = t.send("add_graphic", {
            "shape": "circle",
            "layer": "F.SilkS",
            "width": 0.15,
            "center_x": 30, "center_y": 20,
            "radius": 5,
        })
        t.check("add_graphic_circle", resp, lambda r: (
            assert_(r['shape'] == 'circle', f"shape={r['shape']}"),
        ))

        # ── 9. Add Graphic - Rectangle ──
        resp = t.send("add_graphic", {
            "shape": "rectangle",
            "layer": "F.Fab",
            "width": 0.1,
            "start_x": 2, "start_y": 2,
            "end_x": 58, "end_y": 38,
        })
        t.check("add_graphic_rectangle", resp, lambda r: (
            assert_(r['shape'] == 'rectangle', f"shape={r['shape']}"),
        ))

        # ── 10. Add Zone ──
        print("\n── Add Zone ──")
        resp = t.send("add_zone", {
            "net_name": "GND",
            "layer": "F.Cu",
            "points": [
                {"x": 0, "y": 0},
                {"x": 60, "y": 0},
                {"x": 60, "y": 40},
                {"x": 0, "y": 40},
            ],
            "priority": 0,
        })
        t.check("add_zone", resp, lambda r: (
            assert_(r['net_name'] == 'GND', f"net_name={r['net_name']}"),
            assert_(r.get('ipc_mode') == True, "not in IPC mode"),
        ))

        # ── 11. Refill Zones ──
        print("\n── Refill Zones ──")
        resp = t.send("refill_zones")
        t.check("refill_zones", resp)

        # ── 12. Get Pads ──
        print("\n── Get Pads ──")
        resp = t.send("get_pads")
        t.check("get_pads_all", resp, lambda r: (
            assert_('pads' in r, "missing 'pads'"),
            assert_('count' in r, "missing 'count'"),
            assert_(r.get('ipc_mode') == True, "not in IPC mode"),
        ))

        # If there are components, test filtering by reference
        board_resp = t.send("get_board_info")
        if 'result' in board_resp and board_resp['result'].get('components'):
            first_ref = board_resp['result']['components'][0]['reference']
            resp = t.send("get_pads", {"reference": first_ref})
            t.check(f"get_pads({first_ref})", resp, lambda r: (
                assert_(r['count'] >= 0, f"count={r['count']}"),
                assert_(all('pad_number' in p for p in r['pads']),
                        "pads missing pad_number"),
            ))

        # ── 13. Place Component (if any exist) ──
        print("\n── Place Component ──")
        if 'result' in board_resp and board_resp['result'].get('components'):
            first_ref = board_resp['result']['components'][0]['reference']
            resp = t.send("place_component", {
                "reference": first_ref,
                "x": 30, "y": 20, "rotation": 0,
            })
            t.check(f"place_component({first_ref})", resp, lambda r: (
                assert_(r['reference'] == first_ref, f"ref={r['reference']}"),
                assert_(r['position']['x'] == 30, "wrong x"),
                assert_(r.get('ipc_mode') == True, "not in IPC mode"),
            ))
        else:
            print("  SKIP  place_component (no components on board)")

        # ── 14. Delete Items ──
        print("\n── Delete Items ──")
        # Delete the trace we added earlier (near 10,10)
        resp = t.send("delete_items", {
            "item_type": "track",
            "at_position": {"x": 10, "y": 10, "radius": 2},
        })
        t.check("delete_track_by_position", resp, lambda r: (
            assert_(r['deleted_count'] >= 1, f"deleted_count={r['deleted_count']}"),
            assert_(r.get('ipc_mode') == True, "not in IPC mode"),
        ))

        # Delete the via we added (near 20,20)
        resp = t.send("delete_items", {
            "item_type": "via",
            "at_position": {"x": 20, "y": 20, "radius": 2},
        })
        t.check("delete_via_by_position", resp, lambda r: (
            assert_(r['deleted_count'] >= 1, f"deleted_count={r['deleted_count']}"),
        ))

        # Delete all zones
        resp = t.send("delete_items", {
            "item_type": "zone",
            "all_of_type": True,
        })
        t.check("delete_all_zones", resp, lambda r: (
            assert_(r['deleted_count'] >= 1, f"deleted_count={r['deleted_count']}"),
        ))

        # ── 15. Set Layer Count ──
        print("\n── Set Layer Count ──")
        resp = t.send("set_layer_count", {"count": 4})
        t.check("set_layer_count_4", resp)

        # Reset to 2 layers
        resp = t.send("set_layer_count", {"count": 2})
        t.check("set_layer_count_2", resp)

    finally:
        t.stop()

    return t.summary()


def assert_(condition, msg=""):
    if not condition:
        raise AssertionError(msg)


if __name__ == "__main__":
    success = run_tests()
    sys.exit(0 if success else 1)
