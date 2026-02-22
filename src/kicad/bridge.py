#!/usr/bin/env python3
"""
KiCad MCP Server Python Bridge v2
Schematic-first workflow with S-expression parsing and symbol library reading.
"""

import sys
import json
import os
import uuid
import re
import subprocess
import shutil
import zipfile
import csv
import math
import copy
import traceback
import base64
import glob as globmod
from pathlib import Path
from datetime import date
import sexpdata as _sexpdata

# Try importing optional dependencies
try:
    import requests
    HAS_REQUESTS = True
except ImportError:
    HAS_REQUESTS = False

# Try importing pcbnew for PCB operations
try:
    import pcbnew
    HAS_PCBNEW = True
except ImportError:
    HAS_PCBNEW = False

# Try importing kicad-python IPC API
try:
    from kipy import KiCad as KiPyKiCad
    from kipy.board_types import Track as KiPyTrack, Via as KiPyVia
    from kipy.geometry import Vector2 as KiPyVector2
    HAS_KIPY = True
except ImportError:
    HAS_KIPY = False


def log(msg):
    """Log to stderr (never stdout)."""
    print(f"[bridge] {msg}", file=sys.stderr, flush=True)


def new_uuid():
    """Generate a new UUID string."""
    return str(uuid.uuid4())


# ==============================================================
# S-Expression Parser
# ==============================================================

def parse_sexpr(text):
    """Parse S-expression text into nested Python lists using sexpdata."""
    parsed = _sexpdata.loads(text)
    return _convert_sexp(parsed)


def _convert_sexp(node):
    """Convert sexpdata types to plain Python types (Symbol -> str)."""
    if isinstance(node, _sexpdata.Symbol):
        return str(node)
    elif isinstance(node, list):
        return [_convert_sexp(item) for item in node]
    elif isinstance(node, (int, float, str)):
        return node
    else:
        return str(node)


def _quote_string(s):
    """Quote a string for S-expression output."""
    escaped = s.replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n')
    return f'"{escaped}"'


# Bare keyword values that should NOT be quoted (used as values, not keywords)
_BARE_VALUES = frozenset({
    'yes', 'no', 'hide', 'power',
    'passive', 'input', 'output', 'power_in', 'power_out',
    'bidirectional', 'tri_state', 'unspecified', 'free',
    'open_collector', 'open_emitter', 'no_connect',
    'line', 'inverted', 'clock', 'inverted_clock',
    'input_low', 'clock_low', 'output_low', 'edge_clock_high', 'non_logic',
    'default', 'solid', 'dash', 'dot', 'dash_dot', 'dash_dot_dot',
    'none', 'outline', 'background',
    'left', 'right', 'top', 'bottom', 'mirror',
    'signal', 'user', 'mixed',
})


def _serialize_value(node):
    """Serialize a value (non-keyword). Strings are quoted unless bare keyword."""
    if isinstance(node, str):
        if node in _BARE_VALUES:
            return node
        return _quote_string(node)
    elif isinstance(node, float):
        if node == int(node) and abs(node) < 1e10:
            return str(int(node))
        return f"{node:.6g}"
    elif isinstance(node, int):
        return str(node)
    return str(node)


def serialize_sexpr(node, indent=0):
    """Serialize a parsed S-expression back to formatted text."""
    if not isinstance(node, list):
        return _serialize_value(node)

    if not node:
        return "  " * indent + "()"

    keyword = node[0] if isinstance(node[0], str) else ""
    prefix = "  " * indent

    # Keywords that should always be inline (single line)
    INLINE_KEYWORDS = {
        'at', 'xy', 'size', 'start', 'end', 'mid', 'center',
        'width', 'type', 'color', 'offset', 'length',
        'number', 'name', 'justify', 'thickness',
        'pin_numbers', 'pin_names', 'in_bom', 'on_board', 'exclude_from_sim',
        'dnp', 'unit', 'no_connect', 'page', 'reference',
        'version', 'generator', 'generator_version', 'paper',
        'net', 'fill', 'layer', 'layers', 'drill',
        'lib_id', 'uuid', 'pin', 'path', 'hide',
    }

    # Check if this should be inline
    is_inline = keyword in INLINE_KEYWORDS
    has_sublists = any(isinstance(x, list) for x in node[1:])

    if is_inline or (not has_sublists and _sexpr_len(node) < 100):
        parts = [_serialize_inline(item, i == 0) for i, item in enumerate(node)]
        return prefix + "(" + " ".join(parts) + ")"

    # Check if sublists are all simple and total is short
    if has_sublists:
        all_simple = all(
            not isinstance(x, list) or not any(isinstance(y, list) for y in x)
            for x in node[1:]
        )
        if all_simple and _sexpr_len(node) < 100:
            parts = [_serialize_inline(item, i == 0) for i, item in enumerate(node)]
            return prefix + "(" + " ".join(parts) + ")"

    # Multi-line format
    # Keyword (first element) is unquoted, rest are quoted values
    first_line = prefix + "(" + keyword
    remaining = []
    for item in node[1:]:
        if not isinstance(item, list):
            first_line += " " + _serialize_value(item)
        else:
            remaining.append(item)

    if not remaining:
        return first_line + ")"

    lines = [first_line]
    for item in remaining:
        lines.append(serialize_sexpr(item, indent + 1))
    lines.append(prefix + ")")
    return "\n".join(lines)


def _serialize_inline(node, is_keyword=False):
    """Serialize a node inline (no indentation prefix)."""
    if not isinstance(node, list):
        if is_keyword and isinstance(node, str):
            return node  # Keywords are never quoted
        return _serialize_value(node)
    parts = [_serialize_inline(item, i == 0) for i, item in enumerate(node)]
    return "(" + " ".join(parts) + ")"


def _sexpr_len(node):
    """Estimate the string length of a serialized node (for inline decision)."""
    if not isinstance(node, list):
        return len(str(node)) + 2
    return sum(_sexpr_len(x) for x in node) + len(node) + 2


# ==============================================================
# Symbol Library Reader
# ==============================================================

class SymbolLibrary:
    """Reads and caches KiCad symbol library (.kicad_sym) files."""

    def __init__(self, symbols_path):
        self.symbols_path = Path(symbols_path)
        self.cache = {}  # lib_name -> parsed tree
        self._index = None  # Pre-built search index (lazy init)

    def _load_library(self, lib_name):
        """Load and cache a symbol library file."""
        if lib_name in self.cache:
            return self.cache[lib_name]

        lib_file = self.symbols_path / f"{lib_name}.kicad_sym"
        if not lib_file.exists():
            raise FileNotFoundError(f"Symbol library not found: {lib_file}")

        log(f"Loading symbol library: {lib_file}")
        text = lib_file.read_text(encoding='utf-8')
        tree = parse_sexpr(text)
        self.cache[lib_name] = tree
        return tree

    def get_symbol(self, lib_id):
        """
        Get a symbol definition from a library.
        lib_id format: "Device:R" -> library "Device", symbol "R"
        Returns the symbol S-expression node with lib_id-prefixed names.
        """
        lib_name, sym_name = lib_id.split(':', 1)
        tree = self._load_library(lib_name)

        # Find the symbol in the library
        for item in tree:
            if isinstance(item, list) and len(item) > 1 and item[0] == 'symbol' and item[1] == sym_name:
                return self._prefix_symbol(item, lib_id, sym_name)

        raise ValueError(f"Symbol '{sym_name}' not found in library '{lib_name}'")

    def _prefix_symbol(self, sym_node, lib_id, old_name):
        """Create a copy of a symbol node with lib_id-prefixed parent name.
        Sub-symbols keep their original names (e.g., R_0_1, R_1_1)."""
        result = copy.deepcopy(sym_node)
        result[1] = lib_id
        # Sub-symbols keep their original names - KiCad 9 requires this
        return result

    def get_symbol_pins(self, lib_id):
        """
        Get pin information for a symbol.
        Returns list of dicts with: name, number, x, y, direction, length, type.
        Pin positions are relative to symbol origin.
        Follows 'extends' chain for derived symbols.
        """
        lib_name, sym_name = lib_id.split(':', 1)
        tree = self._load_library(lib_name)

        # Find the raw symbol (before prefixing)
        raw_sym = None
        for item in tree:
            if isinstance(item, list) and len(item) > 1 and item[0] == 'symbol' and item[1] == sym_name:
                raw_sym = item
                break

        if not raw_sym:
            raise ValueError(f"Symbol '{sym_name}' not found in library '{lib_name}'")

        # Check if this symbol extends another (derived symbol)
        extends_name = None
        for sub in raw_sym:
            if isinstance(sub, list) and len(sub) > 1 and sub[0] == 'extends':
                extends_name = str(sub[1])
                break

        if extends_name:
            # Get pins from the parent symbol
            parent_id = f"{lib_name}:{extends_name}"
            return self.get_symbol_pins(parent_id)

        # Extract pins from this symbol directly
        sym = self.get_symbol(lib_id)
        pins = []
        self._extract_pins(sym, pins, lib_id)
        return pins

    def _extract_pins(self, node, pins, lib_id):
        """Recursively find pin definitions in a symbol."""
        if not isinstance(node, list):
            return

        if len(node) > 1 and node[0] == 'symbol' and isinstance(node[1], str):
            name = node[1]
            # Process the _1_1 sub-symbol (unit 1, convert 1) which has the actual pins
            if name.endswith('_1_1'):
                for item in node:
                    if isinstance(item, list) and len(item) > 0 and item[0] == 'pin':
                        pin_info = self._parse_pin(item)
                        if pin_info:
                            pins.append(pin_info)
                return  # Don't recurse further into this sub-symbol

        # Recurse into sub-symbols to find _1_1
        for item in node:
            if isinstance(item, list) and len(item) > 0 and item[0] == 'symbol':
                self._extract_pins(item, pins, lib_id)

    def _parse_pin(self, pin_node):
        """Parse a pin S-expression node into a dict."""
        if pin_node[0] != 'pin':
            return None

        # pin format: (pin <type> <shape> (at x y rot) (length l) (name "n" ...) (number "n" ...))
        pin_type = ''
        pin_shape = ''
        idx = 1
        while idx < len(pin_node) and isinstance(pin_node[idx], str):
            if not pin_type:
                pin_type = pin_node[idx]
            elif not pin_shape:
                pin_shape = pin_node[idx]
            idx += 1

        if not pin_type:
            pin_type = 'passive'

        x, y, direction = 0.0, 0.0, 0.0
        length = 1.27
        name = '~'
        number = '0'

        for item in pin_node:
            if not isinstance(item, list) or len(item) < 2:
                continue
            kw = item[0]
            if kw == 'at':
                x = float(item[1]) if len(item) > 1 else 0
                y = float(item[2]) if len(item) > 2 else 0
                direction = float(item[3]) if len(item) > 3 else 0
            elif kw == 'length':
                length = float(item[1])
            elif kw == 'name':
                name = str(item[1]) if isinstance(item[1], str) else str(item[1])
            elif kw == 'number':
                raw = item[1]
                number = str(int(raw)) if isinstance(raw, float) and raw == int(raw) else str(raw)

        return {
            'name': name,
            'number': number,
            'x': x,
            'y': y,
            'direction': direction,
            'length': length,
            'type': pin_type,
        }

    def build_index(self):
        """Build fast search index by regex-scanning all .kicad_sym files.
        This is much faster than full S-expr parsing — just extracts symbol names,
        descriptions, and keywords using regex patterns."""
        self._index = []
        if not self.symbols_path.exists():
            log(f"Symbol path does not exist: {self.symbols_path}")
            return

        lib_files = sorted(self.symbols_path.glob("*.kicad_sym"))
        log(f"Indexing {len(lib_files)} symbol libraries...")

        for lib_file in lib_files:
            lib_name = lib_file.stem
            try:
                text = lib_file.read_text(encoding='utf-8')
                # Find all top-level symbol definitions using regex
                # (symbol "NAME" ... at depth 1 inside kicad_symbol_lib)
                for m in re.finditer(r'\(symbol\s+"([^"]+)"', text):
                    sym_name = m.group(1)
                    # Skip sub-symbols (e.g., "R_0_1", "R_1_1")
                    if re.search(r'_\d+_\d+$', sym_name):
                        continue

                    # Extract description and keywords from nearby text
                    start = m.end()
                    chunk = text[start:start + 3000]
                    desc = ''
                    keywords = ''

                    dm = re.search(r'\(property\s+"(?:Description|ki_description)"\s+"([^"]*)"', chunk)
                    if dm:
                        desc = dm.group(1)
                    km = re.search(r'\(property\s+"ki_keywords"\s+"([^"]*)"', chunk)
                    if km:
                        keywords = km.group(1)

                    self._index.append({
                        'lib_id': f"{lib_name}:{sym_name}",
                        'name': sym_name,
                        'description': desc,
                        'keywords': keywords,
                        'searchable': f"{sym_name} {desc} {keywords}".lower(),
                    })
            except Exception as e:
                log(f"Warning: Could not index {lib_file}: {e}")

        log(f"Indexed {len(self._index)} symbols")

    def search(self, query, limit=20):
        """Search pre-built symbol index. Instant — no library loading needed.
        Pin info is omitted for speed; use kicad_add_symbol to get pin positions."""
        if self._index is None:
            self.build_index()

        query_lower = query.lower()
        results = []

        for entry in self._index:
            if query_lower in entry['searchable']:
                results.append({
                    'lib_id': entry['lib_id'],
                    'name': entry['name'],
                    'description': entry['description'],
                })

                if len(results) >= limit:
                    break

        return results


# ==============================================================
# Footprint Library Reader
# ==============================================================

class FootprintLibrary:
    """Search KiCad footprint libraries."""

    def __init__(self, footprints_path):
        self.footprints_path = Path(footprints_path)

    def search(self, query, limit=20):
        """Search footprint libraries for matching footprints."""
        query_lower = query.lower()
        results = []

        if not self.footprints_path.exists():
            return results

        for lib_dir in sorted(self.footprints_path.glob("*.pretty")):
            lib_name = lib_dir.stem
            for fp_file in sorted(lib_dir.glob("*.kicad_mod")):
                fp_name = fp_file.stem
                lib_id = f"{lib_name}:{fp_name}"

                if query_lower in lib_id.lower() or query_lower in fp_name.lower():
                    pads = []
                    try:
                        text = fp_file.read_text(encoding='utf-8')
                        tree = parse_sexpr(text)
                        for item in tree:
                            if isinstance(item, list) and len(item) > 1 and item[0] == 'pad':
                                pad_num = str(item[1]) if len(item) > 1 else ''
                                pad_type = item[2] if len(item) > 2 and isinstance(item[2], str) else ''
                                pad_shape = item[3] if len(item) > 3 and isinstance(item[3], str) else ''
                                pads.append({'number': pad_num, 'type': pad_type, 'shape': pad_shape})
                    except Exception:
                        pass

                    results.append({
                        'lib_id': lib_id,
                        'name': fp_name,
                        'description': fp_name.replace('_', ' '),
                        'pads': pads,
                    })

                    if len(results) >= limit:
                        return results

        return results


# ==============================================================
# Schematic Manager
# ==============================================================

class SchematicManager:
    """Manages KiCad schematic (.kicad_sch) files."""

    def __init__(self, symbol_lib):
        self.symbol_lib = symbol_lib
        self.tree = None
        self.path = None
        self.project_name = ''
        self.root_uuid = ''
        self.pwr_counter = 0

    def create_new(self, path, project_name):
        """Create a new empty schematic."""
        self.path = Path(path)
        self.project_name = project_name
        self.root_uuid = new_uuid()
        self.pwr_counter = 0

        self.tree = [
            'kicad_sch',
            ['version', 20250114],
            ['generator', 'kicad-mcp-server'],
            ['generator_version', '2.0'],
            ['uuid', self.root_uuid],
            ['paper', 'A4'],
            ['title_block',
                ['title', project_name],
                ['date', date.today().isoformat()],
                ['rev', '1.0'],
            ],
            ['lib_symbols'],
            ['sheet_instances',
                ['path', '/', ['page', '1']],
            ],
        ]
        self.save()

    def load(self, path):
        """Load an existing schematic."""
        self.path = Path(path)
        text = self.path.read_text(encoding='utf-8')
        self.tree = parse_sexpr(text)

        # Extract root UUID
        for item in self.tree:
            if isinstance(item, list) and len(item) > 1 and item[0] == 'uuid':
                self.root_uuid = str(item[1])
                break

        # Extract project name
        for item in self.tree:
            if isinstance(item, list) and item[0] == 'title_block':
                for sub in item[1:]:
                    if isinstance(sub, list) and sub[0] == 'title' and len(sub) > 1:
                        self.project_name = str(sub[1])
                        break

        # Count existing power symbols for counter
        self.pwr_counter = 0
        for item in self.tree:
            if isinstance(item, list) and len(item) > 1 and item[0] == 'symbol':
                ref = self._get_property(item, 'Reference')
                if ref and ref.startswith('#PWR'):
                    try:
                        num = int(ref[4:])
                        self.pwr_counter = max(self.pwr_counter, num)
                    except ValueError:
                        pass

    def save(self):
        """Save the schematic to disk."""
        text = serialize_sexpr(self.tree)
        self.path.write_text(text, encoding='utf-8')

    def _get_property(self, sym_node, prop_name):
        """Get a property value from a symbol node."""
        for item in sym_node:
            if isinstance(item, list) and len(item) >= 3 and item[0] == 'property' and item[1] == prop_name:
                return str(item[2])
        return ''

    def _find_lib_symbols_index(self):
        """Find the index of the lib_symbols section."""
        for i, item in enumerate(self.tree):
            if isinstance(item, list) and len(item) > 0 and item[0] == 'lib_symbols':
                return i
        # Create it before sheet_instances
        ls = ['lib_symbols']
        si_idx = self._find_sheet_instances_index()
        if si_idx is not None:
            self.tree.insert(si_idx, ls)
            return si_idx
        self.tree.append(ls)
        return len(self.tree) - 1

    def _find_sheet_instances_index(self):
        """Find the index of sheet_instances."""
        for i, item in enumerate(self.tree):
            if isinstance(item, list) and len(item) > 0 and item[0] == 'sheet_instances':
                return i
        return None

    def _has_lib_symbol(self, lib_id):
        """Check if a lib symbol definition exists."""
        idx = self._find_lib_symbols_index()
        ls = self.tree[idx]
        for item in ls[1:]:
            if isinstance(item, list) and len(item) > 1 and item[0] == 'symbol' and item[1] == lib_id:
                return True
        return False

    def _add_lib_symbol(self, lib_id):
        """Add a symbol definition to lib_symbols if not already present.
        For derived symbols (extends), also adds the parent symbol."""
        if self._has_lib_symbol(lib_id):
            return

        # Check if this is a derived symbol with 'extends'
        lib_name, sym_name = lib_id.split(':', 1)
        tree = self.symbol_lib._load_library(lib_name)
        for item in tree:
            if isinstance(item, list) and len(item) > 1 and item[0] == 'symbol' and item[1] == sym_name:
                for sub in item:
                    if isinstance(sub, list) and len(sub) > 1 and sub[0] == 'extends':
                        parent_name = str(sub[1])
                        parent_id = f"{lib_name}:{parent_name}"
                        # Add parent first (recursive — handles chains)
                        self._add_lib_symbol(parent_id)
                        break
                break

        sym_def = self.symbol_lib.get_symbol(lib_id)
        idx = self._find_lib_symbols_index()
        self.tree[idx].append(sym_def)

    def _insert_before_sheet_instances(self, node):
        """Insert a node before the sheet_instances section."""
        si_idx = self._find_sheet_instances_index()
        if si_idx is not None:
            self.tree.insert(si_idx, node)
        else:
            self.tree.append(node)

    def _find_symbol_by_reference(self, reference):
        """Find an existing symbol node by reference designator.
        Returns (index_in_tree, node) or (None, None)."""
        for i, item in enumerate(self.tree):
            if isinstance(item, list) and len(item) > 1 and item[0] == 'symbol':
                ref = self._get_property(item, 'Reference')
                if ref == reference:
                    return i, item
        return None, None

    def _extract_uuids(self, sym_node):
        """Extract the symbol UUID and pin UUIDs from an existing symbol node.
        Returns (sym_uuid, {pin_number: pin_uuid})."""
        sym_uuid = None
        pin_uuids = {}
        for sub in sym_node:
            if isinstance(sub, list) and len(sub) == 2 and sub[0] == 'uuid':
                sym_uuid = sub[1]
            elif isinstance(sub, list) and len(sub) >= 3 and sub[0] == 'pin':
                pin_num = str(sub[1])
                for subsub in sub:
                    if isinstance(subsub, list) and len(subsub) == 2 and subsub[0] == 'uuid':
                        pin_uuids[pin_num] = subsub[1]
        return sym_uuid, pin_uuids

    def _build_symbol_node(self, lib_id, reference, value, x, y, rotation, footprint, sym_uuid, pin_uuids, pins, properties):
        """Build a symbol S-expression node."""
        sym = [
            'symbol',
            ['lib_id', lib_id],
            ['at', x, y, rotation],
            ['unit', 1],
            ['exclude_from_sim', 'no'],
            ['in_bom', 'yes'],
            ['on_board', 'yes'],
            ['dnp', 'no'],
            ['uuid', sym_uuid],
            ['property', 'Reference', reference,
                ['at', x + 2, y, 0],
                ['effects', ['font', ['size', 1.27, 1.27]], ['justify', 'left']],
            ],
            ['property', 'Value', value,
                ['at', x + 2, y + 2, 0],
                ['effects', ['font', ['size', 1.27, 1.27]], ['justify', 'left']],
            ],
            ['property', 'Footprint', footprint or '',
                ['at', x, y, 0],
                ['effects', ['font', ['size', 1.27, 1.27]], ['hide', 'yes']],
            ],
            ['property', 'Datasheet', '~',
                ['at', x, y, 0],
                ['effects', ['font', ['size', 1.27, 1.27]], ['hide', 'yes']],
            ],
        ]

        # Custom properties
        if properties:
            for key, val in properties.items():
                if key not in ('Reference', 'Value', 'Footprint', 'Datasheet'):
                    sym.append(['property', key, str(val),
                        ['at', x, y, 0],
                        ['effects', ['font', ['size', 1.27, 1.27]], ['hide', 'yes']],
                    ])

        # Pin UUID entries — reuse existing UUIDs when available
        for pin in pins:
            pin_num = str(pin['number'])
            pin_uuid = pin_uuids.get(pin_num, new_uuid())
            sym.append(['pin', pin_num, ['uuid', pin_uuid]])

        # Instances block
        sym.append([
            'instances',
            ['project', self.project_name,
                ['path', f'/{self.root_uuid}',
                    ['reference', reference],
                    ['unit', 1],
                ],
            ],
        ])
        return sym

    def add_symbol(self, lib_id, reference, value, x, y, rotation=0, footprint=None, properties=None):
        """Add or update a symbol instance in the schematic.
        If a symbol with the same reference already exists, it is updated in place
        with all UUIDs preserved. Otherwise a new symbol is created."""
        self._add_lib_symbol(lib_id)
        pins = self.symbol_lib.get_symbol_pins(lib_id)

        # Check for existing symbol with same reference
        existing_idx, existing_node = self._find_symbol_by_reference(reference)

        if existing_node is not None:
            # Update in place — preserve UUIDs
            sym_uuid, pin_uuids = self._extract_uuids(existing_node)
            sym_uuid = sym_uuid or new_uuid()
            sym = self._build_symbol_node(
                lib_id, reference, value, x, y, rotation, footprint,
                sym_uuid, pin_uuids, pins, properties)
            self.tree[existing_idx] = sym
            updated = True
        else:
            # New symbol — fresh UUIDs
            sym_uuid = new_uuid()
            sym = self._build_symbol_node(
                lib_id, reference, value, x, y, rotation, footprint,
                sym_uuid, {}, pins, properties)
            self._insert_before_sheet_instances(sym)
            updated = False

        abs_pins = self._calc_absolute_pins(pins, x, y, rotation)
        return {
            'reference': reference,
            'lib_id': lib_id,
            'position': {'x': x, 'y': y},
            'rotation': rotation,
            'uuid': sym_uuid,
            'updated': updated,
            'pins': abs_pins,
        }

    def _calc_absolute_pins(self, pins, sx, sy, rotation):
        """Calculate absolute pin positions given symbol position and rotation."""
        abs_pins = []
        rot_rad = math.radians(rotation)
        cos_r = round(math.cos(rot_rad), 10)
        sin_r = round(math.sin(rot_rad), 10)

        for pin in pins:
            px, py = pin['x'], pin['y']
            # Apply rotation (counterclockwise)
            rx = px * cos_r - py * sin_r
            ry = px * sin_r + py * cos_r
            abs_pins.append({
                'name': pin['name'],
                'number': pin['number'],
                'position': {'x': round(sx + rx, 4), 'y': round(sy + ry, 4)},
                'type': pin['type'],
            })
        return abs_pins

    def _add_wire_segment(self, start_x, start_y, end_x, end_y):
        """Add a single orthogonal wire segment to the schematic."""
        wire_uuid = new_uuid()
        wire = [
            'wire',
            ['pts', ['xy', start_x, start_y], ['xy', end_x, end_y]],
            ['stroke', ['width', 0], ['type', 'default']],
            ['uuid', wire_uuid],
        ]
        self._insert_before_sheet_instances(wire)
        return {
            'start': {'x': start_x, 'y': start_y},
            'end': {'x': end_x, 'y': end_y},
            'uuid': wire_uuid,
        }

    def add_wire(self, start_x, start_y, end_x, end_y):
        """Add a wire to the schematic. Enforces orthogonal (horizontal/vertical) routing.
        If the start and end are diagonal, auto-routes as an L-shaped two-segment path."""
        is_horizontal = abs(start_y - end_y) < 0.001
        is_vertical = abs(start_x - end_x) < 0.001

        if is_horizontal or is_vertical:
            # Already orthogonal — single segment
            return self._add_wire_segment(start_x, start_y, end_x, end_y)

        # Diagonal — auto-route as L-shape (horizontal first, then vertical)
        mid_x = end_x
        mid_y = start_y
        seg1 = self._add_wire_segment(start_x, start_y, mid_x, mid_y)
        seg2 = self._add_wire_segment(mid_x, mid_y, end_x, end_y)
        return {
            'start': {'x': start_x, 'y': start_y},
            'end': {'x': end_x, 'y': end_y},
            'routed': 'L-shape',
            'segments': [seg1, seg2],
        }

    def add_power_symbol(self, net_name, x, y, rotation=0):
        """Add a power symbol (GND, VCC, etc.) to the schematic."""
        lib_id = f"power:{net_name}"
        self._add_lib_symbol(lib_id)

        pins = self.symbol_lib.get_symbol_pins(lib_id)

        self.pwr_counter += 1
        pwr_ref = f"#PWR{self.pwr_counter:02d}"
        sym_uuid = new_uuid()

        sym = [
            'symbol',
            ['lib_id', lib_id],
            ['at', x, y, rotation],
            ['unit', 1],
            ['exclude_from_sim', 'no'],
            ['in_bom', 'yes'],
            ['on_board', 'yes'],
            ['dnp', 'no'],
            ['uuid', sym_uuid],
            ['property', 'Reference', pwr_ref,
                ['at', x, y + 2, 0],
                ['effects', ['font', ['size', 1.27, 1.27]], ['hide', 'yes']],
            ],
            ['property', 'Value', net_name,
                ['at', x, y + 3.5, 0],
                ['effects', ['font', ['size', 1.27, 1.27]]],
            ],
            ['property', 'Footprint', '',
                ['at', x, y, 0],
                ['effects', ['font', ['size', 1.27, 1.27]], ['hide', 'yes']],
            ],
            ['property', 'Datasheet', '',
                ['at', x, y, 0],
                ['effects', ['font', ['size', 1.27, 1.27]], ['hide', 'yes']],
            ],
        ]

        for pin in pins:
            sym.append(['pin', str(pin['number']), ['uuid', new_uuid()]])

        sym.append([
            'instances',
            ['project', self.project_name,
                ['path', f'/{self.root_uuid}',
                    ['reference', pwr_ref],
                    ['unit', 1],
                ],
            ],
        ])

        self._insert_before_sheet_instances(sym)

        abs_pins = self._calc_absolute_pins(pins, x, y, rotation)
        return {
            'net_name': net_name,
            'reference': pwr_ref,
            'position': {'x': x, 'y': y},
            'uuid': sym_uuid,
            'pins': abs_pins,
        }

    def add_label(self, name, x, y, rotation=0, label_type='local'):
        """Add a net label to the schematic."""
        label_uuid = new_uuid()

        if label_type == 'global':
            label = [
                'global_label', name,
                ['shape', 'input'],
                ['at', x, y, rotation],
                ['effects', ['font', ['size', 1.27, 1.27]], ['justify', 'left']],
                ['uuid', label_uuid],
                ['property', 'Intersheet References', '${INTERSHEET_REFS}',
                    ['at', 0, 0, 0],
                    ['effects', ['font', ['size', 1.27, 1.27]], ['hide', 'yes']],
                ],
            ]
        else:
            label = [
                'label', name,
                ['at', x, y, rotation],
                ['effects', ['font', ['size', 1.27, 1.27]], ['justify', 'left', 'bottom']],
                ['uuid', label_uuid],
            ]

        self._insert_before_sheet_instances(label)
        return {
            'name': name,
            'type': label_type,
            'position': {'x': x, 'y': y},
            'uuid': label_uuid,
        }

    def add_no_connect(self, x, y):
        """Add a no-connect flag."""
        nc_uuid = new_uuid()
        nc = ['no_connect', ['at', x, y], ['uuid', nc_uuid]]
        self._insert_before_sheet_instances(nc)
        return {
            'position': {'x': x, 'y': y},
            'uuid': nc_uuid,
        }

    def get_info(self):
        """Parse the schematic and return structured info."""
        symbols = []
        wires = []
        labels = []
        power_symbols = []

        for item in self.tree:
            if not isinstance(item, list) or len(item) < 2:
                continue

            keyword = item[0]

            if keyword == 'symbol':
                sym_info = self._parse_symbol_instance(item)
                if sym_info:
                    if sym_info['reference'].startswith('#PWR'):
                        power_symbols.append(sym_info)
                    else:
                        symbols.append(sym_info)

            elif keyword == 'wire':
                wire_info = self._parse_wire(item)
                if wire_info:
                    wires.append(wire_info)

            elif keyword == 'label':
                li = self._parse_label(item, 'local')
                if li:
                    labels.append(li)

            elif keyword == 'global_label':
                li = self._parse_label(item, 'global')
                if li:
                    labels.append(li)

        return {
            'symbols': symbols,
            'wires': wires,
            'labels': labels,
            'power_symbols': power_symbols,
        }

    def _parse_symbol_instance(self, node):
        """Parse a symbol instance node."""
        lib_id = ''
        x, y, rotation = 0.0, 0.0, 0.0
        sym_uuid = ''
        reference = ''
        value = ''
        footprint = ''

        for item in node[1:]:
            if not isinstance(item, list) or len(item) < 2:
                continue
            kw = item[0]
            if kw == 'lib_id':
                lib_id = str(item[1])
            elif kw == 'at':
                x = float(item[1])
                y = float(item[2]) if len(item) > 2 else 0
                rotation = float(item[3]) if len(item) > 3 else 0
            elif kw == 'uuid':
                sym_uuid = str(item[1])
            elif kw == 'property' and len(item) >= 3:
                pname = item[1]
                pval = str(item[2])
                if pname == 'Reference':
                    reference = pval
                elif pname == 'Value':
                    value = pval
                elif pname == 'Footprint':
                    footprint = pval

        if not reference:
            return None

        # Calculate absolute pin positions
        try:
            lib_pins = self.symbol_lib.get_symbol_pins(lib_id)
            abs_pins = self._calc_absolute_pins(lib_pins, x, y, rotation)
        except Exception:
            abs_pins = []

        return {
            'reference': reference,
            'value': value,
            'lib_id': lib_id,
            'footprint': footprint,
            'position': {'x': x, 'y': y},
            'rotation': rotation,
            'uuid': sym_uuid,
            'pins': abs_pins,
        }

    def _parse_wire(self, node):
        """Parse a wire node."""
        wire_uuid = ''
        sx, sy, ex, ey = 0.0, 0.0, 0.0, 0.0

        for item in node[1:]:
            if not isinstance(item, list):
                continue
            if item[0] == 'uuid' and len(item) > 1:
                wire_uuid = str(item[1])
            elif item[0] == 'pts' and len(item) >= 3:
                pt1 = item[1]
                pt2 = item[2]
                if isinstance(pt1, list) and pt1[0] == 'xy':
                    sx, sy = float(pt1[1]), float(pt1[2])
                if isinstance(pt2, list) and pt2[0] == 'xy':
                    ex, ey = float(pt2[1]), float(pt2[2])

        return {
            'start': {'x': sx, 'y': sy},
            'end': {'x': ex, 'y': ey},
            'uuid': wire_uuid,
        }

    def _parse_label(self, node, label_type):
        """Parse a label or global_label node."""
        name = str(node[1]) if len(node) > 1 and isinstance(node[1], str) else ''
        label_uuid = ''
        x, y = 0.0, 0.0

        for item in node[1:]:
            if not isinstance(item, list):
                continue
            if item[0] == 'uuid' and len(item) > 1:
                label_uuid = str(item[1])
            elif item[0] == 'at' and len(item) >= 3:
                x = float(item[1])
                y = float(item[2])

        return {
            'name': name,
            'type': label_type,
            'position': {'x': x, 'y': y},
            'uuid': label_uuid,
        }

    def annotate(self):
        """Auto-assign reference designators to unannotated symbols."""
        existing = {}  # prefix -> set of used numbers
        unannotated = []  # (tree_index, prefix)

        for i, item in enumerate(self.tree):
            if not isinstance(item, list) or item[0] != 'symbol':
                continue

            ref = self._get_property(item, 'Reference')
            if not ref or ref.startswith('#'):
                continue

            match = re.match(r'^([A-Z]+)(\d+)$', ref)
            if match:
                prefix = match.group(1)
                num = int(match.group(2))
                existing.setdefault(prefix, set()).add(num)
            else:
                prefix_match = re.match(r'^([A-Z]+)', ref)
                if prefix_match:
                    unannotated.append((i, prefix_match.group(1)))

        annotations = []
        for idx, prefix in unannotated:
            nums = existing.setdefault(prefix, set())
            new_num = 1
            while new_num in nums:
                new_num += 1
            nums.add(new_num)
            new_ref = f"{prefix}{new_num}"

            item = self.tree[idx]
            old_ref = ''

            # Update Reference property
            for sub in item:
                if isinstance(sub, list) and len(sub) >= 3 and sub[0] == 'property' and sub[1] == 'Reference':
                    old_ref = str(sub[2])
                    sub[2] = new_ref
                    break

            # Update instances
            for sub in item:
                if isinstance(sub, list) and sub[0] == 'instances':
                    for proj in sub[1:]:
                        if isinstance(proj, list) and proj[0] == 'project':
                            for path_item in proj[1:]:
                                if isinstance(path_item, list) and path_item[0] == 'path':
                                    for ref_item in path_item[1:]:
                                        if isinstance(ref_item, list) and ref_item[0] == 'reference':
                                            ref_item[1] = new_ref

            annotations.append({'old_ref': old_ref, 'new_ref': new_ref})

        return {'annotations': annotations}

    def _find_pin_position(self, reference, pin_number):
        """Find the absolute position of a pin on a placed symbol.
        Returns {'x': float, 'y': float} or None if not found."""
        pin_number_str = str(pin_number)

        for item in self.tree:
            if not isinstance(item, list) or item[0] != 'symbol':
                continue

            ref = self._get_property(item, 'Reference')
            if ref != reference:
                continue

            # Get lib_id and position
            lib_id = ''
            sx, sy, rotation = 0.0, 0.0, 0.0
            for sub in item[1:]:
                if isinstance(sub, list):
                    if sub[0] == 'lib_id' and len(sub) > 1:
                        lib_id = str(sub[1])
                    elif sub[0] == 'at' and len(sub) >= 3:
                        sx = float(sub[1])
                        sy = float(sub[2])
                        rotation = float(sub[3]) if len(sub) > 3 else 0

            if not lib_id:
                continue

            try:
                pins = self.symbol_lib.get_symbol_pins(lib_id)
                abs_pins = self._calc_absolute_pins(pins, sx, sy, rotation)
                for p in abs_pins:
                    if str(p['number']) == pin_number_str:
                        return p['position']
            except Exception:
                pass

        return None

    def connect_pins(self, from_ref, from_pin, to_ref, to_pin):
        """Connect two component pins with orthogonal wires.
        Looks up absolute pin positions and auto-routes between them."""
        from_pos = self._find_pin_position(from_ref, from_pin)
        if not from_pos:
            raise ValueError(f"Pin '{from_pin}' on '{from_ref}' not found in schematic")

        to_pos = self._find_pin_position(to_ref, to_pin)
        if not to_pos:
            raise ValueError(f"Pin '{to_pin}' on '{to_ref}' not found in schematic")

        result = self.add_wire(from_pos['x'], from_pos['y'], to_pos['x'], to_pos['y'])
        result['from'] = {'ref': from_ref, 'pin': str(from_pin), 'position': from_pos}
        result['to'] = {'ref': to_ref, 'pin': str(to_pin), 'position': to_pos}
        return result

    def assign_footprints(self, assignments):
        """Assign or update footprints on schematic symbols."""
        updated = []
        ref_to_fp = {a['reference']: a['footprint'] for a in assignments}

        for item in self.tree:
            if not isinstance(item, list) or item[0] != 'symbol':
                continue

            ref = self._get_property(item, 'Reference')
            if ref not in ref_to_fp:
                continue

            fp = ref_to_fp[ref]
            found = False
            for sub in item:
                if isinstance(sub, list) and len(sub) >= 3 and sub[0] == 'property' and sub[1] == 'Footprint':
                    sub[2] = fp
                    found = True
                    break

            if not found:
                item.append(['property', 'Footprint', fp,
                    ['at', 0, 0, 0],
                    ['effects', ['font', ['size', 1.27, 1.27]], ['hide', 'yes']],
                ])

            updated.append({'reference': ref, 'footprint': fp})

        return {'updated': updated}


# ==============================================================
# PCB Manager
# ==============================================================

class PcbManager:
    """Manages KiCad PCB (.kicad_pcb) files."""

    def __init__(self):
        self.path = None
        self.board = None

    def create_new(self, path, width=100, height=80):
        """Create a new empty PCB file."""
        self.path = Path(path)

        if HAS_PCBNEW:
            self.board = pcbnew.BOARD()
            self._set_outline_pcbnew(width, height)
            pcbnew.SaveBoard(str(self.path), self.board)
        else:
            pcb_tree = [
                'kicad_pcb',
                ['version', 20250114],
                ['generator', 'kicad-mcp-server'],
                ['general', ['thickness', 1.6]],
                ['paper', 'A4'],
                ['layers',
                    [0, 'F.Cu', 'signal'],
                    [31, 'B.Cu', 'signal'],
                    [36, 'B.SilkS', 'user', 'B.Silkscreen'],
                    [37, 'F.SilkS', 'user', 'F.Silkscreen'],
                    [38, 'B.Mask', 'user'],
                    [39, 'F.Mask', 'user'],
                    [44, 'Edge.Cuts', 'user'],
                ],
                ['net', 0, ''],
                ['gr_rect',
                    ['start', 0, 0],
                    ['end', width, height],
                    ['stroke', ['width', 0.05], ['type', 'default']],
                    ['fill', 'none'],
                    ['layer', 'Edge.Cuts'],
                    ['uuid', new_uuid()],
                ],
            ]
            text = serialize_sexpr(pcb_tree)
            self.path.write_text(text, encoding='utf-8')

    def load(self, path):
        """Load an existing PCB."""
        self.path = Path(path)
        if HAS_PCBNEW:
            self.board = pcbnew.LoadBoard(str(self.path))

    def _set_outline_pcbnew(self, width, height):
        """Set rectangular outline using pcbnew API."""
        if not self.board:
            return
        # Remove old edge cuts
        to_remove = [d for d in self.board.GetDrawings() if d.GetLayer() == pcbnew.Edge_Cuts]
        for d in to_remove:
            self.board.Remove(d)

        rect = pcbnew.PCB_SHAPE(self.board)
        rect.SetShape(pcbnew.SHAPE_T_RECT)
        rect.SetStart(pcbnew.VECTOR2I(0, 0))
        rect.SetEnd(pcbnew.VECTOR2I(pcbnew.FromMM(width), pcbnew.FromMM(height)))
        rect.SetLayer(pcbnew.Edge_Cuts)
        rect.SetWidth(pcbnew.FromMM(0.05))
        self.board.Add(rect)

    def set_board_outline(self, width, height, shape='rectangle', corner_radius=None):
        """Set the board outline."""
        if HAS_PCBNEW and self.board:
            self._set_outline_pcbnew(width, height)
            pcbnew.SaveBoard(str(self.path), self.board)
        else:
            text = self.path.read_text(encoding='utf-8')
            tree = parse_sexpr(text)

            # Remove existing gr_rect on Edge.Cuts
            tree = [item for item in tree if not (
                isinstance(item, list) and item[0] in ('gr_rect', 'gr_line') and
                any(isinstance(s, list) and s[0] == 'layer' and
                    (len(s) > 1 and s[1] == 'Edge.Cuts') for s in item)
            )]

            tree.append(['gr_rect',
                ['start', 0, 0], ['end', width, height],
                ['stroke', ['width', 0.05], ['type', 'default']],
                ['fill', 'none'], ['layer', 'Edge.Cuts'], ['uuid', new_uuid()],
            ])

            self.path.write_text(serialize_sexpr(tree), encoding='utf-8')

        return {'width': width, 'height': height, 'shape': shape}

    def place_component(self, reference, x, y, rotation=0, side='front'):
        """Move a component on the PCB."""
        if HAS_PCBNEW and self.board:
            for fp in self.board.GetFootprints():
                if fp.GetReference() == reference:
                    fp.SetPosition(pcbnew.VECTOR2I(pcbnew.FromMM(x), pcbnew.FromMM(y)))
                    fp.SetOrientationDegrees(rotation)
                    if side == 'back' and fp.GetLayer() != pcbnew.B_Cu:
                        fp.Flip(fp.GetPosition(), False)
                    elif side == 'front' and fp.GetLayer() != pcbnew.F_Cu:
                        fp.Flip(fp.GetPosition(), False)
                    pcbnew.SaveBoard(str(self.path), self.board)
                    return {'reference': reference, 'position': {'x': x, 'y': y},
                            'rotation': rotation, 'side': side}
            raise ValueError(f"Component '{reference}' not found on PCB")
        else:
            raise RuntimeError("pcbnew not available - cannot place components. Open KiCad and use the GUI.")

    def add_trace(self, start_x, start_y, end_x, end_y, width=0.25, layer='F.Cu', net_name=None):
        """Add a copper trace."""
        if HAS_PCBNEW and self.board:
            track = pcbnew.PCB_TRACK(self.board)
            track.SetStart(pcbnew.VECTOR2I(pcbnew.FromMM(start_x), pcbnew.FromMM(start_y)))
            track.SetEnd(pcbnew.VECTOR2I(pcbnew.FromMM(end_x), pcbnew.FromMM(end_y)))
            track.SetWidth(pcbnew.FromMM(width))
            track.SetLayer(pcbnew.F_Cu if layer == 'F.Cu' else pcbnew.B_Cu)
            if net_name:
                ni = self.board.FindNet(net_name)
                if ni:
                    track.SetNet(ni)
            self.board.Add(track)
            pcbnew.SaveBoard(str(self.path), self.board)
        else:
            # Direct file manipulation
            text = self.path.read_text(encoding='utf-8')
            tree = parse_sexpr(text)
            tree.append(['segment',
                ['start', start_x, start_y], ['end', end_x, end_y],
                ['width', width], ['layer', layer], ['net', 0], ['uuid', new_uuid()],
            ])
            self.path.write_text(serialize_sexpr(tree), encoding='utf-8')

        return {
            'start': {'x': start_x, 'y': start_y},
            'end': {'x': end_x, 'y': end_y},
            'width': width, 'layer': layer, 'net_name': net_name or '',
        }

    def add_via(self, x, y, size=0.8, drill=0.4, net_name=None):
        """Add a via."""
        if HAS_PCBNEW and self.board:
            via = pcbnew.PCB_VIA(self.board)
            via.SetPosition(pcbnew.VECTOR2I(pcbnew.FromMM(x), pcbnew.FromMM(y)))
            via.SetWidth(pcbnew.FromMM(size))
            via.SetDrill(pcbnew.FromMM(drill))
            if net_name:
                ni = self.board.FindNet(net_name)
                if ni:
                    via.SetNet(ni)
            self.board.Add(via)
            pcbnew.SaveBoard(str(self.path), self.board)
        else:
            text = self.path.read_text(encoding='utf-8')
            tree = parse_sexpr(text)
            tree.append(['via',
                ['at', x, y], ['size', size], ['drill', drill],
                ['layers', 'F.Cu', 'B.Cu'], ['net', 0], ['uuid', new_uuid()],
            ])
            self.path.write_text(serialize_sexpr(tree), encoding='utf-8')

        return {'position': {'x': x, 'y': y}, 'size': size, 'drill': drill, 'net_name': net_name or ''}

    def get_info(self):
        """Get board information."""
        if HAS_PCBNEW and self.board:
            components = []
            for fp in self.board.GetFootprints():
                pos = fp.GetPosition()
                components.append({
                    'reference': fp.GetReference(),
                    'value': fp.GetValue(),
                    'footprint': str(fp.GetFPID().GetUniStringLibId()),
                    'position': {'x': pcbnew.ToMM(pos.x), 'y': pcbnew.ToMM(pos.y)},
                    'rotation': fp.GetOrientationDegrees(),
                    'side': 'front' if fp.GetLayer() == pcbnew.F_Cu else 'back',
                })
            nets = []
            net_map = self.board.GetNetInfo().NetsByNetcode()
            for code in net_map:
                ni = net_map[code]
                nets.append({'name': ni.GetNetname(), 'code': ni.GetNetCode()})
            tracks = list(self.board.GetTracks())
            track_count = len([t for t in tracks if not isinstance(t, pcbnew.PCB_VIA)])
            via_count = len([t for t in tracks if isinstance(t, pcbnew.PCB_VIA)])
            bbox = self.board.GetBoardEdgesBoundingBox()
            return {
                'board_width': pcbnew.ToMM(bbox.GetWidth()),
                'board_height': pcbnew.ToMM(bbox.GetHeight()),
                'components': components, 'nets': nets,
                'track_count': track_count,
                'via_count': via_count,
            }
        else:
            # Parse PCB file directly
            text = self.path.read_text(encoding='utf-8')
            tree = parse_sexpr(text)
            components, nets = [], []
            track_count, via_count = 0, 0
            width, height = 0, 0

            for item in tree:
                if not isinstance(item, list) or not item:
                    continue
                kw = item[0]
                if kw == 'footprint':
                    comp = self._parse_footprint_node(item)
                    if comp:
                        components.append(comp)
                elif kw == 'net' and len(item) >= 3:
                    nets.append({'name': str(item[2]), 'code': int(item[1])})
                elif kw == 'segment':
                    track_count += 1
                elif kw == 'via':
                    via_count += 1
                elif kw == 'gr_rect':
                    for sub in item:
                        if isinstance(sub, list):
                            if sub[0] == 'start' and len(sub) >= 3:
                                sx, sy = float(sub[1]), float(sub[2])
                            elif sub[0] == 'end' and len(sub) >= 3:
                                ex, ey = float(sub[1]), float(sub[2])
                    width = abs(ex - sx) if 'ex' in dir() else 0
                    height = abs(ey - sy) if 'ey' in dir() else 0

            return {
                'board_width': width, 'board_height': height,
                'components': components, 'nets': nets,
                'track_count': track_count, 'via_count': via_count,
            }

    def _parse_footprint_node(self, node):
        """Parse a footprint from PCB tree."""
        fp_name = str(node[1]) if len(node) > 1 and isinstance(node[1], str) else ''
        reference, value = '', ''
        x, y, rotation = 0.0, 0.0, 0.0
        layer = 'F.Cu'

        for item in node:
            if not isinstance(item, list) or not item:
                continue
            kw = item[0]
            if kw == 'at' and len(item) >= 3:
                x, y = float(item[1]), float(item[2])
                rotation = float(item[3]) if len(item) > 3 else 0
            elif kw == 'layer' and len(item) > 1:
                layer = str(item[1])
            elif kw == 'property' and len(item) >= 3:
                if item[1] == 'Reference':
                    reference = str(item[2])
                elif item[1] == 'Value':
                    value = str(item[2])
            elif kw == 'fp_text' and len(item) >= 3:
                if item[1] == 'reference':
                    reference = str(item[2])
                elif item[1] == 'value':
                    value = str(item[2])

        return {
            'reference': reference, 'value': value, 'footprint': fp_name,
            'position': {'x': x, 'y': y}, 'rotation': rotation,
            'side': 'front' if 'F.' in layer else 'back',
        }

    # --- IPC-only stubs (these features require live KiCad connection) ---
    def add_zone(self, *args, **kwargs):
        raise RuntimeError("add_zone requires IPC connection (use_ipc_api: true with KiCad running)")

    def add_text(self, *args, **kwargs):
        raise RuntimeError("add_text requires IPC connection (use_ipc_api: true with KiCad running)")

    def add_graphic(self, *args, **kwargs):
        raise RuntimeError("add_graphic requires IPC connection (use_ipc_api: true with KiCad running)")

    def delete_items(self, *args, **kwargs):
        raise RuntimeError("delete_items requires IPC connection (use_ipc_api: true with KiCad running)")

    def get_pads(self, *args, **kwargs):
        raise RuntimeError("get_pads requires IPC connection (use_ipc_api: true with KiCad running)")

    def refill_zones(self, *args, **kwargs):
        raise RuntimeError("refill_zones requires IPC connection (use_ipc_api: true with KiCad running)")

    def set_layer_count(self, *args, **kwargs):
        raise RuntimeError("set_layer_count requires IPC connection (use_ipc_api: true with KiCad running)")

    def save(self):
        """Save the PCB file."""
        if HAS_PCBNEW and self.board:
            pcbnew.SaveBoard(str(self.path), self.board)


# ==============================================================
# IPC PCB Manager (kicad-python / kipy)
# ==============================================================

class IpcPcbManager:
    """Manages PCB operations via KiCad IPC API (kicad-python/kipy).
    Requires a running KiCad 9 instance with IPC API server enabled."""

    @staticmethod
    def _to_mm(nanometers):
        """Convert nanometers (kipy internal unit) to millimeters."""
        return nanometers / 1_000_000

    # Layer name to BoardLayer enum mapping
    LAYER_MAP = {
        'F.Cu': 3,    # BL_F_Cu
        'B.Cu': 34,   # BL_B_Cu
        'In1.Cu': 4, 'In2.Cu': 5, 'In3.Cu': 6, 'In4.Cu': 7,
        'F.SilkS': 40, 'B.SilkS': 39,
        'F.Mask': 42,  'B.Mask': 41,
        'F.Paste': 44, 'B.Paste': 43,
        'F.Fab': 46,   'B.Fab': 45,
        'F.CrtYd': 48, 'B.CrtYd': 49,
        'Edge.Cuts': 47,
    }

    def __init__(self):
        self._kicad = None
        self._board = None

    def connect(self):
        """Establish IPC connection to running KiCad."""
        if not HAS_KIPY:
            raise RuntimeError(
                "kicad-python (kipy) not installed. "
                "Install with: pip install kicad-python"
            )
        try:
            # Use 10s timeout — KiCad dialogs (e.g. revert) can be slow
            self._kicad = KiPyKiCad(timeout_ms=10000)
            self._kicad.ping()
            self._board = self._kicad.get_board()
            if self._board is None:
                raise RuntimeError("No PCB document open in KiCad")
            log("IPC API connected to KiCad successfully")
        except Exception as e:
            self._kicad = None
            self._board = None
            raise RuntimeError(f"Failed to connect to KiCad IPC API: {e}")

    def is_connected(self):
        """Check if IPC connection is alive."""
        if not self._kicad or not self._board:
            return False
        try:
            self._kicad.ping()
            return True
        except Exception:
            self._kicad = None
            self._board = None
            return False

    def _ensure_connected(self):
        """Ensure we have a live connection, attempt reconnect if not."""
        if not self.is_connected():
            self.connect()

    def _refresh_gui(self):
        """Force KiCad GUI to repaint by saving then reverting.
        KiCad 9's GUI doesn't repaint after IPC commits, so we
        save to disk then revert to force a visual refresh."""
        try:
            self._board.save()
            self._board.revert()
            log("IPC GUI refreshed (save+revert)")
        except Exception as e:
            log(f"IPC GUI refresh failed: {e} (changes are saved to disk)")

    def _layer_id(self, layer_name):
        """Convert layer name string to BoardLayer int."""
        return self.LAYER_MAP.get(layer_name, 3)  # default F.Cu

    def _layer_name(self, layer_id):
        """Convert BoardLayer int to layer name string."""
        for name, lid in self.LAYER_MAP.items():
            if lid == layer_id:
                return name
        return 'F.Cu'

    def _find_net(self, net_name):
        """Find a net by name. Returns the Net object or None."""
        if not net_name:
            return None
        for net in self._board.get_nets():
            if net.name == net_name:
                return net
        return None

    def place_component(self, reference, x, y, rotation=0, side='front'):
        """Move a component on the PCB via IPC API."""
        self._ensure_connected()

        for fp in self._board.get_footprints():
            if fp.reference_field.text.value == reference:
                commit = self._board.begin_commit()
                try:
                    from kipy.board_types import Angle as KiPyAngle, from_mm as kipy_from_mm
                    fp.position = KiPyVector2.from_xy(kipy_from_mm(x), kipy_from_mm(y))
                    fp.orientation = KiPyAngle.from_degrees(rotation)
                    # Handle side: flip layer if needed
                    target_layer = 3 if side == 'front' else 34  # BL_F_Cu / BL_B_Cu
                    if fp.layer != target_layer:
                        fp.layer = target_layer
                    self._board.update_items([fp])
                    self._board.push_commit(commit, f"Place {reference} at ({x},{y})")
                    self._refresh_gui()
                except Exception:
                    self._board.drop_commit(commit)
                    raise
                return {
                    'reference': reference,
                    'position': {'x': x, 'y': y},
                    'rotation': rotation,
                    'side': side,
                    'ipc_mode': True,
                }
        raise ValueError(f"Component '{reference}' not found on PCB")

    def add_trace(self, start_x, start_y, end_x, end_y, width=0.25, layer='F.Cu', net_name=None):
        """Add a copper trace via IPC API."""
        self._ensure_connected()
        from kipy.board_types import from_mm as kipy_from_mm

        commit = self._board.begin_commit()
        try:
            track = KiPyTrack()
            track.start = KiPyVector2.from_xy(kipy_from_mm(start_x), kipy_from_mm(start_y))
            track.end = KiPyVector2.from_xy(kipy_from_mm(end_x), kipy_from_mm(end_y))
            track.width = kipy_from_mm(width)
            track.layer = self._layer_id(layer)
            net = self._find_net(net_name)
            if net:
                track.net = net
            self._board.create_items([track])
            self._board.push_commit(commit, f"Add trace on {layer}")
            self._refresh_gui()
        except Exception:
            self._board.drop_commit(commit)
            raise

        return {
            'start': {'x': start_x, 'y': start_y},
            'end': {'x': end_x, 'y': end_y},
            'width': width, 'layer': layer, 'net_name': net_name or '',
            'ipc_mode': True,
        }

    def add_via(self, x, y, size=0.8, drill=0.4, net_name=None):
        """Add a via via IPC API."""
        self._ensure_connected()
        from kipy.board_types import from_mm as kipy_from_mm

        commit = self._board.begin_commit()
        try:
            via = KiPyVia()
            via.position = KiPyVector2.from_xy(kipy_from_mm(x), kipy_from_mm(y))
            via.diameter = kipy_from_mm(size)
            via.drill_diameter = kipy_from_mm(drill)
            net = self._find_net(net_name)
            if net:
                via.net = net
            self._board.create_items([via])
            self._board.push_commit(commit, f"Add via at ({x},{y})")
            self._refresh_gui()
        except Exception:
            self._board.drop_commit(commit)
            raise

        return {
            'position': {'x': x, 'y': y},
            'size': size, 'drill': drill, 'net_name': net_name or '',
            'ipc_mode': True,
        }

    def set_board_outline(self, width, height, shape='rectangle', corner_radius=None):
        """Set board outline via IPC API."""
        self._ensure_connected()
        from kipy.board_types import BoardRectangle, from_mm as kipy_from_mm

        commit = self._board.begin_commit()
        try:
            # Remove existing Edge.Cuts shapes
            existing = self._board.get_shapes()
            edge_shapes = [s for s in existing if s.layer == 47]  # BL_Edge_Cuts
            if edge_shapes:
                self._board.remove_items(edge_shapes)

            # Create rectangle on Edge.Cuts
            rect = BoardRectangle()
            rect.top_left = KiPyVector2.from_xy(kipy_from_mm(0), kipy_from_mm(0))
            rect.bottom_right = KiPyVector2.from_xy(kipy_from_mm(width), kipy_from_mm(height))
            rect.layer = 47  # BL_Edge_Cuts
            rect.attributes.stroke.width = kipy_from_mm(0.05)
            self._board.create_items([rect])
            self._board.push_commit(commit, f"Set board outline {width}x{height}mm")
            self._refresh_gui()
        except Exception:
            self._board.drop_commit(commit)
            raise

        return {'width': width, 'height': height, 'shape': shape, 'ipc_mode': True}

    def get_info(self):
        """Get board information via IPC API."""
        self._ensure_connected()

        components = []
        for fp in self._board.get_footprints():
            pos = fp.position
            components.append({
                'reference': fp.reference_field.text.value,
                'value': fp.value_field.text.value,
                'footprint': '',
                'position': {'x': self._to_mm(pos.x), 'y': self._to_mm(pos.y)},
                'rotation': fp.orientation.degrees,
                'side': 'front' if fp.layer == 3 else 'back',
            })

        nets = []
        for net in self._board.get_nets():
            nets.append({'name': net.name, 'code': net.code})

        tracks = self._board.get_tracks()
        vias = self._board.get_vias()

        # Board dimensions from Edge.Cuts shapes
        board_width, board_height = 0.0, 0.0
        for shape in self._board.get_shapes():
            if shape.layer == 47:  # BL_Edge_Cuts
                bb = shape.bounding_box()
                if bb:
                    board_width = self._to_mm(abs(bb.size.x))
                    board_height = self._to_mm(abs(bb.size.y))
                    break

        return {
            'board_width': board_width, 'board_height': board_height,
            'components': components, 'nets': nets,
            'track_count': len(tracks), 'via_count': len(vias),
            'ipc_mode': True,
        }

    def add_zone(self, net_name, layer='F.Cu', points=None, priority=0, min_clearance=None):
        """Add a copper fill zone via IPC API."""
        self._ensure_connected()
        from kipy.board_types import Zone, from_mm as kipy_from_mm
        from kipy.geometry import PolygonWithHoles, PolyLineNode

        if not points or len(points) < 3:
            raise ValueError("Zone requires at least 3 outline points")

        commit = self._board.begin_commit()
        try:
            zone = Zone()
            zone.layers = [self._layer_id(layer)]
            zone.priority = priority

            net = self._find_net(net_name)
            if net:
                zone.net = net

            # Build outline: Zone → PolygonWithHoles → PolyLine → PolyLineNodes
            pwh = PolygonWithHoles()
            pl = pwh.outline
            for pt in points:
                pl.append(PolyLineNode.from_xy(kipy_from_mm(pt['x']), kipy_from_mm(pt['y'])))
            pl.closed = True
            zone.outline = pwh

            if min_clearance is not None:
                zone.clearance = kipy_from_mm(min_clearance)

            self._board.create_items([zone])
            self._board.push_commit(commit, f"Add zone ({net_name}) on {layer}")
            self._refresh_gui()
        except Exception:
            self._board.drop_commit(commit)
            raise

        return {
            'net_name': net_name, 'layer': layer,
            'points': points, 'priority': priority,
            'ipc_mode': True,
        }

    def add_text(self, text, x, y, layer='F.SilkS', size=1.0, thickness=0.15, rotation=0):
        """Add text to the PCB via IPC API."""
        self._ensure_connected()
        from kipy.board_types import BoardText, Angle as KiPyAngle, from_mm as kipy_from_mm

        commit = self._board.begin_commit()
        try:
            bt = BoardText()
            bt.value = text
            bt.position = KiPyVector2.from_xy(kipy_from_mm(x), kipy_from_mm(y))
            bt.layer = self._layer_id(layer)
            bt.attributes.size = KiPyVector2.from_xy(kipy_from_mm(size), kipy_from_mm(size))
            bt.attributes.stroke_width = kipy_from_mm(thickness)
            if rotation:
                bt.attributes.angle = KiPyAngle.from_degrees(rotation)

            self._board.create_items([bt])
            self._board.push_commit(commit, f"Add text '{text}' on {layer}")
            self._refresh_gui()
        except Exception:
            self._board.drop_commit(commit)
            raise

        return {
            'text': text, 'position': {'x': x, 'y': y},
            'layer': layer, 'size': size,
            'ipc_mode': True,
        }

    def add_graphic(self, shape, layer='F.SilkS', width=0.12, **kwargs):
        """Add a graphic shape (line/circle/arc/rectangle) via IPC API."""
        self._ensure_connected()
        from kipy.board_types import (
            BoardSegment, BoardCircle, BoardArc, BoardRectangle,
            from_mm as kipy_from_mm,
        )

        commit = self._board.begin_commit()
        try:
            layer_id = self._layer_id(layer)

            if shape == 'line':
                item = BoardSegment()
                item.start = KiPyVector2.from_xy(
                    kipy_from_mm(kwargs['start_x']), kipy_from_mm(kwargs['start_y']))
                item.end = KiPyVector2.from_xy(
                    kipy_from_mm(kwargs['end_x']), kipy_from_mm(kwargs['end_y']))
                item.layer = layer_id
                item.attributes.stroke.width = kipy_from_mm(width)

            elif shape == 'circle':
                item = BoardCircle()
                item.center = KiPyVector2.from_xy(
                    kipy_from_mm(kwargs['center_x']), kipy_from_mm(kwargs['center_y']))
                item.radius = kipy_from_mm(kwargs['radius'])
                item.layer = layer_id
                item.attributes.stroke.width = kipy_from_mm(width)

            elif shape == 'arc':
                item = BoardArc()
                # Arc defined by start, mid, end points (kipy API)
                # We compute start/mid/end from center, radius, angles
                import math
                cx = kipy_from_mm(kwargs['center_x'])
                cy = kipy_from_mm(kwargs['center_y'])
                r = kipy_from_mm(kwargs['radius'])
                sa = math.radians(kwargs.get('start_angle', 0))
                ea = math.radians(kwargs.get('end_angle', 90))
                ma = (sa + ea) / 2  # mid angle
                item.start = KiPyVector2.from_xy(
                    int(cx + r * math.cos(sa)), int(cy + r * math.sin(sa)))
                item.mid = KiPyVector2.from_xy(
                    int(cx + r * math.cos(ma)), int(cy + r * math.sin(ma)))
                item.end = KiPyVector2.from_xy(
                    int(cx + r * math.cos(ea)), int(cy + r * math.sin(ea)))
                item.layer = layer_id
                item.attributes.stroke.width = kipy_from_mm(width)

            elif shape == 'rectangle':
                item = BoardRectangle()
                item.top_left = KiPyVector2.from_xy(
                    kipy_from_mm(kwargs['start_x']), kipy_from_mm(kwargs['start_y']))
                item.bottom_right = KiPyVector2.from_xy(
                    kipy_from_mm(kwargs['end_x']), kipy_from_mm(kwargs['end_y']))
                item.layer = layer_id
                item.attributes.stroke.width = kipy_from_mm(width)

            else:
                raise ValueError(f"Unknown shape type: {shape}")

            self._board.create_items([item])
            self._board.push_commit(commit, f"Add {shape} on {layer}")
            self._refresh_gui()
        except Exception:
            self._board.drop_commit(commit)
            raise

        return {'shape': shape, 'layer': layer, 'ipc_mode': True}

    def delete_items(self, item_type, references=None, at_position=None, all_of_type=False):
        """Delete items from the PCB via IPC API."""
        self._ensure_connected()

        to_delete = []

        if item_type == 'footprint':
            items = self._board.get_footprints()
            if references:
                to_delete = [fp for fp in items
                             if fp.reference_field.text.value in references]
            elif all_of_type:
                to_delete = list(items)
        elif item_type == 'track':
            items = list(self._board.get_tracks())
            if all_of_type:
                to_delete = items
            elif at_position:
                to_delete = self._filter_by_position(items, at_position, 'track')
        elif item_type == 'via':
            items = list(self._board.get_vias())
            if all_of_type:
                to_delete = items
            elif at_position:
                to_delete = self._filter_by_position(items, at_position, 'via')
        elif item_type == 'zone':
            items = list(self._board.get_zones())
            if all_of_type:
                to_delete = items
            elif at_position:
                to_delete = self._filter_by_position(items, at_position, 'zone')
        elif item_type == 'text':
            items = list(self._board.get_text())
            if all_of_type:
                to_delete = items
            elif at_position:
                to_delete = self._filter_by_position(items, at_position, 'text')
        elif item_type == 'graphic':
            items = [s for s in self._board.get_shapes()
                     if s.layer != 47]  # exclude Edge.Cuts
            if all_of_type:
                to_delete = items
            elif at_position:
                to_delete = self._filter_by_position(items, at_position, 'graphic')

        if not to_delete:
            return {'deleted_count': 0, 'item_type': item_type, 'ipc_mode': True}

        commit = self._board.begin_commit()
        try:
            self._board.remove_items(to_delete)
            self._board.push_commit(commit, f"Delete {len(to_delete)} {item_type}(s)")
            self._refresh_gui()
        except Exception:
            self._board.drop_commit(commit)
            raise

        return {'deleted_count': len(to_delete), 'item_type': item_type, 'ipc_mode': True}

    def _filter_by_position(self, items, at_position, item_type):
        """Filter items by proximity to a position."""
        from kipy.board_types import from_mm as kipy_from_mm
        cx = kipy_from_mm(at_position['x'])
        cy = kipy_from_mm(at_position['y'])
        radius = kipy_from_mm(at_position.get('radius', 1))
        radius_sq = radius * radius

        result = []
        for item in items:
            try:
                if item_type in ('track',):
                    # Check if either endpoint is near
                    for pt in (item.start, item.end):
                        dx = pt.x - cx
                        dy = pt.y - cy
                        if dx * dx + dy * dy <= radius_sq:
                            result.append(item)
                            break
                elif item_type in ('via', 'zone', 'text', 'graphic'):
                    pos = item.position
                    dx = pos.x - cx
                    dy = pos.y - cy
                    if dx * dx + dy * dy <= radius_sq:
                        result.append(item)
            except Exception:
                pass
        return result

    def get_pads(self, reference=None):
        """Get pad information from the PCB via IPC API.
        Uses board.get_pads() for all pads. If reference is given, filters
        by proximity to the matching footprint's bounding box."""
        self._ensure_connected()

        # If filtering by reference, find that footprint's position to filter nearby pads
        filter_pos = None
        filter_radius_sq = None
        if reference:
            for fp in self._board.get_footprints():
                if fp.reference_field.text.value == reference:
                    filter_pos = fp.position
                    # Use a generous radius (50mm) to catch all pads of a component
                    from kipy.board_types import from_mm as kipy_from_mm
                    r = kipy_from_mm(50)
                    filter_radius_sq = r * r
                    break
            if filter_pos is None:
                return {'pads': [], 'count': 0, 'ipc_mode': True,
                        'error': f"Component '{reference}' not found"}

        pads = []
        for pad in self._board.get_pads():
            pos = pad.position

            # Filter by proximity to footprint if reference given
            if filter_pos is not None:
                dx = pos.x - filter_pos.x
                dy = pos.y - filter_pos.y
                if dx * dx + dy * dy > filter_radius_sq:
                    continue

            pads.append({
                'pad_number': pad.number,
                'position': {
                    'x': round(self._to_mm(pos.x), 4),
                    'y': round(self._to_mm(pos.y), 4),
                },
                'net': pad.net.name if pad.net else '',
            })

        return {'pads': pads, 'count': len(pads), 'ipc_mode': True}

    def refill_zones(self):
        """Refill all copper zones via IPC API."""
        self._ensure_connected()

        zones = list(self._board.get_zones())
        if not zones:
            return {'refilled_count': 0, 'ipc_mode': True}

        # board.refill_zones() is a standalone operation (not inside a commit)
        # It blocks until KiCad finishes refilling
        self._board.refill_zones(block=True, max_poll_seconds=60.0)
        self._refresh_gui()

        return {'refilled_count': len(zones), 'ipc_mode': True}

    def set_layer_count(self, count):
        """Set the number of copper layers via IPC API."""
        self._ensure_connected()

        if count < 1 or count > 32 or (count > 2 and count % 2 != 0):
            raise ValueError(f"Invalid layer count: {count}. Must be 1, 2, or even number up to 32.")

        # Get current non-copper layers to preserve them
        current_layers = self._board.get_enabled_layers()
        # Filter out copper layers (IDs 0-33 are copper in KiCad)
        non_copper = [l for l in current_layers if l > 33]

        self._board.set_enabled_layers(copper_layer_count=count, layers=non_copper)
        self._refresh_gui()

        return {'layer_count': count, 'ipc_mode': True}

    def save(self):
        """No-op for IPC mode — KiCad owns the file."""
        if self._board:
            self._board.save()

    def load(self, path):
        """No-op for IPC mode — board is accessed via running KiCad."""
        pass

    def create_new(self, path, width=100, height=80):
        """Cannot create new PCB via IPC — must use file-based approach."""
        raise RuntimeError(
            "Cannot create a new PCB via IPC API. "
            "Create the project first, then open it in KiCad."
        )


# ==============================================================
# KiCad CLI Runner
# ==============================================================

class KicadCli:
    """Runs kicad-cli commands."""

    def __init__(self, cli_path):
        self.cli_path = cli_path

    def run_erc(self, schematic_path):
        """Run ERC on a schematic."""
        output_path = str(schematic_path).replace('.kicad_sch', '_erc.json')
        cmd = [self.cli_path, 'sch', 'erc',
               '--format', 'json', '--output', output_path,
               '--severity-all', str(schematic_path)]
        log(f"Running ERC: {' '.join(cmd)}")

        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        except FileNotFoundError:
            return {'errors': [{'type': 'cli_error', 'message': f'kicad-cli not found at {self.cli_path}',
                                'severity': 'error', 'location': {}}],
                    'warning_count': 0, 'error_count': 1}

        errors, warnings, errs = [], 0, 0
        try:
            if os.path.exists(output_path):
                with open(output_path, 'r') as f:
                    erc_data = json.load(f)
                # KiCad 9 puts violations under sheets[].violations
                all_violations = []
                for sheet in erc_data.get('sheets', []):
                    all_violations.extend(sheet.get('violations', []))
                # Also check top-level for backwards compat
                all_violations.extend(erc_data.get('violations', []))
                for v in all_violations:
                    sev = v.get('severity', 'error')
                    errors.append({'type': v.get('type', ''), 'message': v.get('description', ''),
                                   'severity': sev, 'location': v.get('pos', {})})
                    if sev == 'error':
                        errs += 1
                    else:
                        warnings += 1
                os.remove(output_path)
        except Exception as e:
            log(f"ERC parse error: {e}")
            if result.returncode != 0:
                errors.append({'type': 'erc_error', 'message': result.stderr or 'ERC failed',
                               'severity': 'error', 'location': {}})
                errs = 1

        return {'errors': errors, 'warning_count': warnings, 'error_count': errs}

    def run_drc(self, pcb_path):
        """Run DRC on a PCB."""
        output_path = str(pcb_path).replace('.kicad_pcb', '_drc.json')
        cmd = [self.cli_path, 'pcb', 'drc',
               '--format', 'json', '--output', output_path,
               '--severity-all', str(pcb_path)]
        log(f"Running DRC: {' '.join(cmd)}")

        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        except FileNotFoundError:
            return {'errors': [{'type': 'cli_error', 'message': f'kicad-cli not found at {self.cli_path}',
                                'severity': 'error', 'location': {}}],
                    'warning_count': 0, 'error_count': 1}

        errors, warnings, errs = [], 0, 0
        try:
            if os.path.exists(output_path):
                with open(output_path, 'r') as f:
                    drc_data = json.load(f)
                # KiCad 9 puts violations under sheets[].violations
                all_violations = []
                for sheet in drc_data.get('sheets', []):
                    all_violations.extend(sheet.get('violations', []))
                all_violations.extend(drc_data.get('violations', []))
                for v in all_violations:
                    sev = v.get('severity', 'error')
                    errors.append({'type': v.get('type', ''), 'message': v.get('description', ''),
                                   'severity': sev, 'location': v.get('pos', {})})
                    if sev == 'error':
                        errs += 1
                    else:
                        warnings += 1
                os.remove(output_path)
        except Exception as e:
            log(f"DRC parse error: {e}")
            if result.returncode != 0:
                errors.append({'type': 'drc_error', 'message': result.stderr or 'DRC failed',
                               'severity': 'error', 'location': {}})
                errs = 1

        return {'errors': errors, 'warning_count': warnings, 'error_count': errs}

    def update_pcb_from_schematic(self, schematic_path, pcb_path):
        """Update PCB from schematic by exporting netlist, then placing footprints.
        Uses pcbnew API when available, falls back to file-based PCB writing."""
        # Step 1: Export netlist from schematic
        netlist_path = str(schematic_path).replace('.kicad_sch', '.net')
        cmd = [self.cli_path, 'sch', 'export', 'netlist',
               '--format', 'kicadsexpr',
               '--output', netlist_path,
               str(schematic_path)]
        log(f"Exporting netlist: {' '.join(cmd)}")

        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        except FileNotFoundError:
            raise RuntimeError(f"kicad-cli not found at {self.cli_path}")

        if result.returncode != 0:
            raise RuntimeError(f"Netlist export failed: {result.stderr or 'Unknown error'}")

        # Step 2: Parse netlist to get components and nets
        netlist_text = Path(netlist_path).read_text(encoding='utf-8')
        netlist_tree = parse_sexpr(netlist_text)

        components = []  # [{ref, value, footprint}]
        nets = []        # [{code, name, nodes: [(ref, pin)]}]

        for item in netlist_tree:
            if not isinstance(item, list) or not item:
                continue
            if item[0] == 'components':
                for comp in item[1:]:
                    if isinstance(comp, list) and comp[0] == 'comp':
                        ref = val = fp = ''
                        for sub in comp:
                            if isinstance(sub, list) and len(sub) > 1:
                                if sub[0] == 'ref': ref = str(sub[1])
                                elif sub[0] == 'value': val = str(sub[1])
                                elif sub[0] == 'footprint': fp = str(sub[1])
                        if ref and fp:
                            components.append({'ref': ref, 'value': val, 'footprint': fp})
            elif item[0] == 'nets':
                for net in item[1:]:
                    if isinstance(net, list) and net[0] == 'net':
                        net_name = ''
                        net_code = 0
                        nodes = []
                        for sub in net:
                            if isinstance(sub, list) and len(sub) > 1:
                                if sub[0] == 'name': net_name = str(sub[1])
                                elif sub[0] == 'code': net_code = int(sub[1])
                                elif sub[0] == 'node':
                                    n_ref = n_pin = ''
                                    for s2 in sub:
                                        if isinstance(s2, list) and len(s2) > 1:
                                            if s2[0] == 'ref': n_ref = str(s2[1])
                                            elif s2[0] == 'pin': n_pin = str(int(s2[1]) if isinstance(s2[1], float) and s2[1] == int(s2[1]) else s2[1])
                                    if n_ref and n_pin:
                                        nodes.append((n_ref, n_pin))
                        if net_name:
                            nets.append({'code': net_code, 'name': net_name, 'nodes': nodes})

        # Clean up netlist file
        try:
            os.remove(netlist_path)
        except OSError:
            pass

        if not components:
            return {'message': 'No components with footprints found in schematic.', 'components_placed': 0}

        # Step 3: Place footprints on PCB
        placed = self._place_footprints_on_pcb(pcb_path, components, nets)

        return {
            'message': f'PCB updated: {placed} components placed from schematic.',
            'components_placed': placed,
            'components': [c['ref'] for c in components],
        }

    def _place_footprints_on_pcb(self, pcb_path, components, nets):
        """Place footprints on a PCB file using pcbnew or file-based approach."""
        footprints_path = Path(self.cli_path).parent.parent / 'share' / 'kicad' / 'footprints'

        if HAS_PCBNEW:
            return self._place_footprints_pcbnew(pcb_path, components, nets, footprints_path)
        else:
            return self._place_footprints_file(pcb_path, components, footprints_path)

    def _place_footprints_pcbnew(self, pcb_path, components, nets, footprints_path):
        """Place footprints using pcbnew API."""
        board = pcbnew.LoadBoard(str(pcb_path))

        # Get existing footprint references to avoid duplicates
        existing_refs = {fp.GetReference() for fp in board.GetFootprints()}

        # Create IO plugin for loading footprints
        io = pcbnew.PCB_IO_KICAD_SEXPR()

        placed = 0
        spacing_x = 10  # mm between components
        start_x, start_y = 50, 50  # starting position in mm

        for i, comp in enumerate(components):
            if comp['ref'] in existing_refs:
                log(f"Component {comp['ref']} already on PCB, skipping")
                continue

            fp_id = comp['footprint']
            lib_name, fp_name = fp_id.split(':', 1) if ':' in fp_id else ('', fp_id)
            lib_path = str(footprints_path / f"{lib_name}.pretty")

            try:
                fp = io.FootprintLoad(lib_path, fp_name)
                fp.SetReference(comp['ref'])
                fp.SetValue(comp['value'])
                # Place in a grid pattern
                col = placed % 5
                row = placed // 5
                x = start_x + col * spacing_x
                y = start_y + row * spacing_x
                fp.SetPosition(pcbnew.VECTOR2I(pcbnew.FromMM(x), pcbnew.FromMM(y)))
                board.Add(fp)
                placed += 1
                log(f"Placed {comp['ref']} ({fp_id}) at ({x}, {y})")
            except Exception as e:
                log(f"Failed to load footprint {fp_id}: {e}")

        # Add nets to the board
        for net_info in nets:
            net_name = net_info['name']
            # Skip unconnected nets
            if net_name.startswith('unconnected-'):
                continue
            existing = board.FindNet(net_name)
            if not existing or not existing.GetNetname():
                ni = pcbnew.NETINFO_ITEM(board, net_name)
                board.Add(ni)

        # Assign nets to pads
        for net_info in nets:
            net_name = net_info['name']
            if net_name.startswith('unconnected-'):
                continue
            net = board.FindNet(net_name)
            if not net:
                continue
            for ref, pin in net_info['nodes']:
                for fp in board.GetFootprints():
                    if fp.GetReference() == ref:
                        for pad in fp.Pads():
                            if pad.GetNumber() == pin:
                                pad.SetNet(net)

        pcbnew.SaveBoard(str(pcb_path), board)
        return placed

    def _place_footprints_file(self, pcb_path, components, footprints_path):
        """Place footprints using file-based S-expression manipulation (no pcbnew)."""
        pcb_text = Path(pcb_path).read_text(encoding='utf-8')
        pcb_tree = parse_sexpr(pcb_text)

        # Get existing footprint references
        existing_refs = set()
        for item in pcb_tree:
            if isinstance(item, list) and item[0] == 'footprint':
                for sub in item:
                    if isinstance(sub, list) and len(sub) >= 3 and sub[0] == 'property':
                        if sub[1] == 'Reference':
                            existing_refs.add(str(sub[2]))

        placed = 0
        spacing_x = 10
        start_x, start_y = 50, 50

        for i, comp in enumerate(components):
            if comp['ref'] in existing_refs:
                continue

            fp_id = comp['footprint']
            lib_name, fp_name = fp_id.split(':', 1) if ':' in fp_id else ('', fp_id)
            fp_path = footprints_path / f"{lib_name}.pretty" / f"{fp_name}.kicad_mod"

            if not fp_path.exists():
                log(f"Footprint file not found: {fp_path}")
                continue

            try:
                fp_text = fp_path.read_text(encoding='utf-8')
                fp_tree = parse_sexpr(fp_text)

                # Update reference and value in footprint
                for sub in fp_tree:
                    if isinstance(sub, list) and len(sub) >= 3 and sub[0] == 'property':
                        if sub[1] == 'Reference':
                            sub[2] = comp['ref']
                        elif sub[1] == 'Value':
                            sub[2] = comp['value']

                # Set position
                col = placed % 5
                row = placed // 5
                x = start_x + col * spacing_x
                y = start_y + row * spacing_x

                # Update or add 'at' node
                has_at = False
                for sub in fp_tree:
                    if isinstance(sub, list) and sub[0] == 'at':
                        sub[1] = x
                        sub[2] = y
                        has_at = True
                        break
                if not has_at:
                    fp_tree.insert(2, ['at', x, y, 0])

                # Update UUID
                for sub in fp_tree:
                    if isinstance(sub, list) and sub[0] == 'uuid':
                        sub[1] = new_uuid()
                        break

                pcb_tree.append(fp_tree)
                placed += 1
                log(f"Placed {comp['ref']} ({fp_id}) at ({x}, {y}) [file-based]")
            except Exception as e:
                log(f"Failed to place footprint {fp_id}: {e}")

        Path(pcb_path).write_text(serialize_sexpr(pcb_tree), encoding='utf-8')
        return placed

    def export_gerbers(self, pcb_path, output_dir):
        """Export Gerber + drill files."""
        os.makedirs(str(output_dir), exist_ok=True)
        out = str(output_dir) + '/'

        # Gerbers
        cmd = [self.cli_path, 'pcb', 'export', 'gerbers', '--output', out, str(pcb_path)]
        log(f"Exporting Gerbers: {' '.join(cmd)}")
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            raise RuntimeError(f"Gerber export failed: {r.stderr}")

        # Drill
        cmd = [self.cli_path, 'pcb', 'export', 'drill', '--output', out, str(pcb_path)]
        log(f"Exporting drills: {' '.join(cmd)}")
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            raise RuntimeError(f"Drill export failed: {r.stderr}")

        return str(output_dir)

    def export_schematic_png(self, schematic_path):
        """Export schematic to SVG, convert to PNG via cairosvg, return base64-encoded PNG."""
        output_dir = str(Path(schematic_path).parent / '_preview')
        os.makedirs(output_dir, exist_ok=True)

        cmd = [self.cli_path, 'sch', 'export', 'svg',
               '--output', output_dir,
               '--no-background-color',
               '--exclude-drawing-sheet',
               str(schematic_path)]
        log(f"Exporting schematic SVG: {' '.join(cmd)}")

        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        except FileNotFoundError:
            raise RuntimeError(f"kicad-cli not found at {self.cli_path}")

        if r.returncode != 0:
            raise RuntimeError(f"SVG export failed: {r.stderr or r.stdout}")

        # kicad-cli outputs one SVG per page, find the first one
        svg_files = sorted(globmod.glob(os.path.join(output_dir, '*.svg')))
        if not svg_files:
            raise RuntimeError("SVG export produced no files")

        svg_path = svg_files[0]

        # Convert SVG to PNG using cairosvg (uses KiCad's bundled cairo-2.dll)
        # Render at high resolution first, then auto-crop to content bounds
        png_path = svg_path.replace('.svg', '.png')
        try:
            import cairosvg
            cairosvg.svg2png(url=svg_path, write_to=png_path, output_width=4096)
        except Exception as e:
            raise RuntimeError(f"SVG to PNG conversion failed: {e}")

        # Auto-crop whitespace: the SVG covers the full schematic sheet but
        # the actual content is only a small portion. Crop to content bounds
        # so components fill the image instead of appearing tiny.
        try:
            from PIL import Image
            img = Image.open(png_path)
            bbox = img.getbbox()  # bounding box of non-transparent pixels
            if bbox:
                padding = 40  # px padding around content
                x0 = max(0, bbox[0] - padding)
                y0 = max(0, bbox[1] - padding)
                x1 = min(img.width, bbox[2] + padding)
                y1 = min(img.height, bbox[3] + padding)
                img = img.crop((x0, y0, x1, y1))
            # Add white background (SVG has transparent bg)
            if img.mode == 'RGBA':
                bg = Image.new('RGB', img.size, (255, 255, 255))
                bg.paste(img, mask=img.split()[3])
                img = bg
            img.save(png_path)
        except Exception as e:
            log(f"Auto-crop failed, using uncropped image: {e}")

        with open(png_path, 'rb') as f:
            png_data = f.read()

        # Clean up
        for fp in svg_files:
            try:
                os.remove(fp)
            except OSError:
                pass
        try:
            os.remove(png_path)
        except OSError:
            pass
        try:
            os.rmdir(output_dir)
        except OSError:
            pass

        return base64.b64encode(png_data).decode('ascii')

    def render_pcb_png(self, pcb_path, width=1024, height=1024):
        """Render PCB to PNG using kicad-cli pcb render, return base64-encoded PNG."""
        output_path = str(Path(pcb_path).parent / '_preview_pcb.png')

        cmd = [self.cli_path, 'pcb', 'render',
               '--output', output_path,
               '--width', str(width),
               '--height', str(height),
               '--side', 'top',
               '--background', 'opaque',
               '--quality', 'basic',
               '--preset', 'follow_pcb_editor',
               str(pcb_path)]
        log(f"Rendering PCB PNG: {' '.join(cmd)}")

        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        except FileNotFoundError:
            raise RuntimeError(f"kicad-cli not found at {self.cli_path}")

        if r.returncode != 0:
            raise RuntimeError(f"PCB render failed: {r.stderr or r.stdout}")

        if not os.path.exists(output_path):
            raise RuntimeError("PCB render produced no output file")

        with open(output_path, 'rb') as f:
            png_data = f.read()

        os.remove(output_path)
        return base64.b64encode(png_data).decode('ascii')


# ==============================================================
# External API Clients
# ==============================================================

class LcscClient:
    """JLCPCB/LCSC parts search."""

    def __init__(self, api_key='', api_secret=''):
        self.api_key = api_key
        self.api_secret = api_secret

    def search(self, query, in_stock_only=True, limit=10):
        if not HAS_REQUESTS:
            return {'results': [], 'error': 'Python requests library not installed. Install with: pip install requests'}

        try:
            url = 'https://jlcpcb.com/api/overseas-pcb-order/v1/shoppingCart/smtGood/selectSmtComponentList'
            payload = {'keyword': query, 'currentPage': 1, 'pageSize': limit}
            resp = requests.post(url, json=payload, headers={'Content-Type': 'application/json'}, timeout=15)

            if resp.status_code == 200:
                data = resp.json()
                results = []
                for item in data.get('data', {}).get('componentPageInfo', {}).get('list', []):
                    prices = item.get('componentPrices', [])
                    results.append({
                        'lcsc_part': item.get('componentCode', ''),
                        'mpn': item.get('componentModelEn', ''),
                        'manufacturer': item.get('componentBrandEn', ''),
                        'description': item.get('describe', ''),
                        'price': prices[0].get('productPrice', 0) if prices else 0,
                        'stock': item.get('stockCount', 0),
                        'basic_part': item.get('componentLibraryType', '') == 'base',
                        'datasheet_url': item.get('dataManualUrl', ''),
                    })
                return {'results': results}
            return {'results': [], 'error': f'HTTP {resp.status_code}'}
        except Exception as e:
            return {'results': [], 'error': str(e)}

    def part_details(self, lcsc_part):
        if not HAS_REQUESTS:
            return {'error': 'Python requests library not installed'}
        try:
            url = 'https://jlcpcb.com/api/overseas-pcb-order/v1/shoppingCart/smtGood/selectSmtComponentDetail'
            resp = requests.post(url, json={'componentCode': lcsc_part},
                                 headers={'Content-Type': 'application/json'}, timeout=15)
            if resp.status_code == 200:
                d = resp.json().get('data', {})
                return {
                    'lcsc_part': d.get('componentCode', lcsc_part),
                    'mpn': d.get('componentModelEn', ''),
                    'manufacturer': d.get('componentBrandEn', ''),
                    'description': d.get('describe', ''),
                    'package': d.get('componentSpecificationEn', ''),
                    'stock': d.get('stockCount', 0),
                    'basic_part': d.get('componentLibraryType', '') == 'base',
                    'datasheet_url': d.get('dataManualUrl', ''),
                    'price_breaks': [], 'parameters': {},
                }
            return {'error': f'HTTP {resp.status_code}'}
        except Exception as e:
            return {'error': str(e)}


class SnapedaClient:
    """SnapEDA parts search."""

    def __init__(self, api_key=''):
        self.api_key = api_key

    def search(self, query, limit=10):
        if not HAS_REQUESTS:
            return {'results': [], 'error': 'Python requests library not installed'}
        try:
            url = f'https://www.snapeda.com/api/v1/parts/?q={query}&limit={limit}'
            headers = {}
            if self.api_key:
                headers['Authorization'] = f'Token {self.api_key}'
            resp = requests.get(url, headers=headers, timeout=15)
            if resp.status_code == 200:
                data = resp.json()
                results = []
                for item in data.get('results', []):
                    results.append({
                        'part_number': item.get('part_number', ''),
                        'manufacturer': item.get('manufacturer', {}).get('name', ''),
                        'description': item.get('short_description', ''),
                        'has_symbol': item.get('has_symbol', False),
                        'has_footprint': item.get('has_footprint', False),
                        'snapeda_url': item.get('url', ''),
                    })
                return {'results': results}
            return {'results': [], 'error': f'HTTP {resp.status_code}'}
        except Exception as e:
            return {'results': [], 'error': str(e)}

    def download(self, part_url, project_path, fmt='kicad'):
        if not HAS_REQUESTS:
            return {'error': 'Python requests library not installed', 'symbol_installed': False, 'footprint_installed': False}
        return {
            'error': f'SnapEDA download requires manual download. Visit {part_url} and download KiCad format files.',
            'symbol_installed': False, 'footprint_installed': False,
        }


# ==============================================================
# Main Bridge Class
# ==============================================================

class KicadBridge:
    """Main bridge handling all commands."""

    def __init__(self, config):
        self.config = config
        self.projects_dir = config.get('projects_dir', '')
        self.symbol_lib = SymbolLibrary(config.get('kicad_symbols_path', ''))
        self.footprint_lib = FootprintLibrary(config.get('kicad_footprints_path', ''))
        self.schematic = SchematicManager(self.symbol_lib)
        self.pcb = PcbManager()
        self.cli = KicadCli(config.get('kicad_cli_path', ''))
        self.lcsc = LcscClient(config.get('lcsc_api_key', ''), config.get('lcsc_api_secret', ''))
        self.snapeda = SnapedaClient(config.get('snapeda_api_key', ''))
        self.current_project_path = None
        self.current_project_name = None

        # Schematic editor process (for live refresh via kill+relaunch)
        self._eeschema_proc = None
        self._eeschema_path = None

        # IPC API support
        self.use_ipc_api = config.get('use_ipc_api', False)
        self.ipc_pcb = None
        if self.use_ipc_api and HAS_KIPY:
            self.ipc_pcb = IpcPcbManager()
            try:
                self.ipc_pcb.connect()
                log("IPC API mode enabled and connected")
            except Exception as e:
                log(f"IPC API connection failed at startup: {e} (will retry on PCB operations)")

    def _require_project(self):
        if not self.current_project_path:
            raise RuntimeError("No project open. Use create_project first.")

    def _require_project_or_ipc(self):
        """Require either a local project or an active IPC connection."""
        if self.current_project_path:
            return
        if self.use_ipc_api and self.ipc_pcb and self.ipc_pcb.is_connected():
            return
        raise RuntimeError("No project open and no IPC connection. Use create_project or open_pcb_editor first.")

    def _launch_eeschema(self, sch_path):
        """Launch eeschema and store the process handle."""
        eeschema_exe = str(Path(self.config.get('kicad_cli_path', '')).parent / 'eeschema.exe')
        log(f"Launching eeschema: {eeschema_exe} {sch_path}")
        self._eeschema_proc = subprocess.Popen(
            [eeschema_exe, str(sch_path)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self._eeschema_path = str(sch_path)

    def _refresh_schematic_editor(self):
        """Refresh eeschema by killing and relaunching it.
        Only acts if eeschema was launched by us via open_schematic_editor."""
        if self._eeschema_proc is None:
            return
        # Check if still running
        if self._eeschema_proc.poll() is not None:
            # User closed it — don't relaunch
            self._eeschema_proc = None
            self._eeschema_path = None
            log("eeschema was closed by user, skipping refresh")
            return
        try:
            self._eeschema_proc.terminate()
            self._eeschema_proc.wait(timeout=5)
        except Exception as e:
            log(f"Failed to terminate eeschema: {e}")
            try:
                self._eeschema_proc.kill()
                self._eeschema_proc.wait(timeout=3)
            except Exception:
                pass

        # Remove lock file left behind by killed eeschema
        try:
            lock_file = Path(self._eeschema_path + ".lck")
            if lock_file.exists():
                lock_file.unlink()
                log(f"Removed stale lock file: {lock_file}")
        except Exception as e:
            log(f"Failed to remove lock file: {e}")

        # Small delay to ensure process fully exited and file handles released
        import time
        time.sleep(0.5)

        # Relaunch
        self._launch_eeschema(self._eeschema_path)
        log("eeschema refreshed (kill+relaunch)")

    def _get_pcb_manager(self):
        """Get the appropriate PCB manager (IPC or file-based).
        Returns IpcPcbManager if IPC is configured and connected,
        otherwise falls back to PcbManager."""
        if self.use_ipc_api and self.ipc_pcb:
            try:
                if self.ipc_pcb.is_connected():
                    return self.ipc_pcb
                self.ipc_pcb.connect()
                return self.ipc_pcb
            except Exception as e:
                log(f"IPC API unavailable, falling back to file-based PCB: {e}")
        return self.pcb

    # --- Project ---

    def handle_create_project(self, params):
        name = params['project_name']
        w = params.get('board_width', self.config.get('default_board_width', 100))
        h = params.get('board_height', self.config.get('default_board_height', 80))

        project_dir = Path(self.projects_dir) / name
        project_dir.mkdir(parents=True, exist_ok=True)

        # .kicad_pro
        pro_path = project_dir / f"{name}.kicad_pro"
        pro_path.write_text(json.dumps({
            "meta": {"filename": f"{name}.kicad_pro", "version": 1},
            "text_variables": {},
        }, indent=2), encoding='utf-8')

        # Schematic
        sch_path = project_dir / f"{name}.kicad_sch"
        self.schematic.create_new(sch_path, name)

        # PCB
        pcb_path = project_dir / f"{name}.kicad_pcb"
        self.pcb.create_new(pcb_path, w, h)

        self.current_project_path = str(project_dir)
        self.current_project_name = name

        return {'project_path': str(project_dir), 'schematic_path': str(sch_path), 'pcb_path': str(pcb_path)}

    def handle_save(self, params):
        self._require_project_or_ipc()
        sch_saved = pcb_saved = False
        if self.schematic.path:
            self.schematic.save()
            sch_saved = True
        if self.pcb.path:
            self.pcb.save()
            pcb_saved = True
        # Also save IPC board to disk if connected
        if self.ipc_pcb and self.ipc_pcb.is_connected():
            self.ipc_pcb.save()
            pcb_saved = True
        return {'schematic_saved': sch_saved, 'pcb_saved': pcb_saved}

    # --- Preview ---

    def handle_preview_schematic(self, params):
        self._require_project()
        # Save first so export sees latest state
        if self.schematic.path:
            self.schematic.save()
        png_b64 = self.cli.export_schematic_png(self.schematic.path)
        info = self.schematic.get_info()
        summary = (
            f"Schematic preview: {len(info['symbols'])} symbols, "
            f"{len(info['wires'])} wires, {len(info['power_symbols'])} power symbols, "
            f"{len(info['labels'])} labels"
        )
        return {
            '_preview': True,
            'image_data': png_b64,
            'mime_type': 'image/png',
            'summary': summary,
        }

    def handle_preview_pcb(self, params):
        self._require_project_or_ipc()
        # Save IPC board to disk first so kicad-cli sees latest state
        if self.ipc_pcb and self.ipc_pcb.is_connected():
            self.ipc_pcb.save()
        elif self.pcb.path:
            self.pcb.save()

        # Determine PCB path for kicad-cli
        pcb_path = self.pcb.path
        if not pcb_path and self.current_project_path:
            pcb_path = Path(self.current_project_path) / f"{self.current_project_name}.kicad_pcb"

        width = params.get('width', 1024)
        height = params.get('height', 1024)
        png_b64 = self.cli.render_pcb_png(pcb_path, width, height)

        # Get info from IPC or file-based
        pcb = self._get_pcb_manager()
        info = pcb.get_info()
        summary = (
            f"PCB preview ({info['board_width']}x{info['board_height']}mm): "
            f"{len(info['components'])} components, {info['track_count']} tracks, "
            f"{info['via_count']} vias"
        )
        return {
            '_preview': True,
            'image_data': png_b64,
            'mime_type': 'image/png',
            'summary': summary,
        }

    # --- Schematic ---

    def handle_add_symbol(self, params):
        self._require_project()
        r = self.schematic.add_symbol(
            params['lib_id'], params['reference'], params.get('value', ''),
            params['x'], params['y'], params.get('rotation', 0),
            params.get('footprint'), params.get('properties'))
        self.schematic.save()
        return r

    def handle_add_wire(self, params):
        self._require_project()
        r = self.schematic.add_wire(params['start_x'], params['start_y'], params['end_x'], params['end_y'])
        self.schematic.save()
        return r

    def handle_add_power_symbol(self, params):
        self._require_project()
        r = self.schematic.add_power_symbol(params['net_name'], params['x'], params['y'], params.get('rotation', 0))
        self.schematic.save()
        return r

    def handle_add_label(self, params):
        self._require_project()
        r = self.schematic.add_label(params['name'], params['x'], params['y'],
                                     params.get('rotation', 0), params.get('type', 'local'))
        self.schematic.save()
        return r

    def handle_add_no_connect(self, params):
        self._require_project()
        r = self.schematic.add_no_connect(params['x'], params['y'])
        self.schematic.save()
        return r

    def handle_get_schematic_info(self, params):
        self._require_project()
        return self.schematic.get_info()

    def handle_annotate(self, params):
        self._require_project()
        r = self.schematic.annotate()
        self.schematic.save()
        return r

    def handle_assign_footprints(self, params):
        self._require_project()
        r = self.schematic.assign_footprints(params['assignments'])
        self.schematic.save()
        return r

    def handle_connect_pins(self, params):
        self._require_project()
        r = self.schematic.connect_pins(
            params['from_ref'], params['from_pin'],
            params['to_ref'], params['to_pin'])
        self.schematic.save()
        return r

    def handle_refresh_schematic(self, params):
        """Kill and relaunch eeschema to show latest schematic state."""
        if self._eeschema_proc is None:
            raise RuntimeError("Schematic editor not open. Use open_schematic_editor first.")
        self._refresh_schematic_editor()
        return {'refreshed': True, 'message': 'Schematic editor refreshed.'}

    def handle_run_erc(self, params):
        self._require_project()
        return self.cli.run_erc(self.schematic.path)

    # --- PCB ---

    def handle_update_pcb_from_schematic(self, params):
        self._require_project()
        # Save schematic first so the netlist export sees latest state
        if self.schematic.path:
            self.schematic.save()
        r = self.cli.update_pcb_from_schematic(self.schematic.path, self.pcb.path)
        # Reload PCB so subsequent operations see the new footprints
        if self.pcb.path:
            self.pcb.load(self.pcb.path)
        return r

    def handle_set_board_outline(self, params):
        self._require_project_or_ipc()
        pcb = self._get_pcb_manager()
        return pcb.set_board_outline(params['width'], params['height'],
                                     params.get('shape', 'rectangle'), params.get('corner_radius'))

    def handle_place_component(self, params):
        self._require_project_or_ipc()
        pcb = self._get_pcb_manager()
        return pcb.place_component(params['reference'], params['x'], params['y'],
                                   params.get('rotation', 0), params.get('side', 'front'))

    def handle_add_trace(self, params):
        self._require_project_or_ipc()
        pcb = self._get_pcb_manager()
        return pcb.add_trace(params['start_x'], params['start_y'], params['end_x'], params['end_y'],
                             params.get('width', 0.25), params.get('layer', 'F.Cu'), params.get('net_name'))

    def handle_add_via(self, params):
        self._require_project_or_ipc()
        pcb = self._get_pcb_manager()
        return pcb.add_via(params['x'], params['y'], params.get('size', 0.8),
                           params.get('drill', 0.4), params.get('net_name'))

    def handle_get_board_info(self, params):
        self._require_project_or_ipc()
        pcb = self._get_pcb_manager()
        return pcb.get_info()

    def handle_ipc_status(self, params):
        """Report IPC API connection status.
        Attempts reconnection if IPC is configured but not connected."""
        status = {
            'kipy_installed': HAS_KIPY,
            'ipc_enabled': self.use_ipc_api,
            'ipc_connected': False,
        }
        if self.ipc_pcb:
            if not self.ipc_pcb.is_connected():
                # Try to reconnect — user may have enabled API since last attempt
                try:
                    self.ipc_pcb.connect()
                    log("IPC reconnected via ipc_status check")
                except Exception:
                    pass
            status['ipc_connected'] = self.ipc_pcb.is_connected()
        return status

    def handle_add_zone(self, params):
        self._require_project_or_ipc()
        pcb = self._get_pcb_manager()
        return pcb.add_zone(
            net_name=params['net_name'],
            layer=params.get('layer', 'F.Cu'),
            points=params['points'],
            priority=params.get('priority', 0),
            min_clearance=params.get('min_clearance'),
        )

    def handle_add_text(self, params):
        self._require_project_or_ipc()
        pcb = self._get_pcb_manager()
        return pcb.add_text(
            text=params['text'],
            x=params['x'], y=params['y'],
            layer=params.get('layer', 'F.SilkS'),
            size=params.get('size', 1.0),
            thickness=params.get('thickness', 0.15),
            rotation=params.get('rotation', 0),
        )

    def handle_add_graphic(self, params):
        self._require_project_or_ipc()
        pcb = self._get_pcb_manager()
        shape = params['shape']
        kwargs = {}
        for key in ('start_x', 'start_y', 'end_x', 'end_y',
                     'center_x', 'center_y', 'radius',
                     'start_angle', 'end_angle'):
            if key in params:
                kwargs[key] = params[key]
        return pcb.add_graphic(
            shape=shape,
            layer=params.get('layer', 'F.SilkS'),
            width=params.get('width', 0.12),
            **kwargs,
        )

    def handle_delete_items(self, params):
        self._require_project_or_ipc()
        pcb = self._get_pcb_manager()
        return pcb.delete_items(
            item_type=params['item_type'],
            references=params.get('references'),
            at_position=params.get('at_position'),
            all_of_type=params.get('all_of_type', False),
        )

    def handle_get_pads(self, params):
        self._require_project_or_ipc()
        pcb = self._get_pcb_manager()
        return pcb.get_pads(reference=params.get('reference'))

    def handle_refill_zones(self, params):
        self._require_project_or_ipc()
        pcb = self._get_pcb_manager()
        return pcb.refill_zones()

    def handle_set_layer_count(self, params):
        self._require_project_or_ipc()
        pcb = self._get_pcb_manager()
        return pcb.set_layer_count(count=params['count'])

    def _try_ipc_connect(self, wait_seconds, app_name):
        """Try to connect to KiCad IPC API with retries.
        Returns (connected: bool, message: str).
        Note: On Windows, ZeroMQ IPC doesn't create a visible socket file,
        so we can't check for its existence — just retry the connection."""
        import time

        if not HAS_KIPY:
            return False, "kicad-python (kipy) not installed. Install with: pip install kicad-python"

        if not self.ipc_pcb:
            self.ipc_pcb = IpcPcbManager()

        # Wait for the app to start up
        log(f"Waiting {wait_seconds}s for {app_name} to start...")
        time.sleep(wait_seconds)

        # Retry connection up to 6 times with 3s backoff
        # Total wait after initial: ~18s (enough for slow KiCad startups)
        last_error = ""
        for attempt in range(6):
            try:
                self.ipc_pcb.connect()
                self.use_ipc_api = True
                log(f"IPC API connected after launching {app_name} (attempt {attempt + 1})")
                return True, "Connected"
            except Exception as e:
                last_error = str(e)
                log(f"IPC connection attempt {attempt + 1}/6 failed: {e}")
                if "no handler" in str(e).lower():
                    # KiCad is responding but API handlers aren't registered —
                    # API plugin may not be enabled, but give it more time
                    time.sleep(3)
                elif attempt < 5:
                    time.sleep(3)

        # Provide helpful error message
        if "no handler" in last_error.lower():
            hint = (
                " The KiCad IPC socket exists but is not responding to API commands. "
                "This usually means the KiCad API plugin is not fully enabled. "
                "Go to KiCad > Preferences > Preferences > Plugins > Enable KiCad API, "
                "click OK, then CLOSE and REOPEN KiCad completely (not just the PCB editor). "
                "Then call kicad_open_pcb_editor again."
            )
        else:
            hint = (
                " Make sure KiCad is running and the IPC API is enabled: "
                "KiCad > Preferences > Preferences > Plugins > Enable KiCad API. "
                "You may also need to open the PCB editor (not just the project manager)."
            )

        return False, f"IPC connection failed after 6 attempts: {last_error}.{hint}"

    def handle_open_project(self, params):
        """Launch KiCad with a project file, then connect via IPC."""
        self._require_project()
        pro_path = Path(self.current_project_path) / f"{self.current_project_name}.kicad_pro"
        if not pro_path.exists():
            raise RuntimeError(f"Project file not found: {pro_path}")

        kicad_exe = str(Path(self.config.get('kicad_cli_path', '')).parent / 'kicad.exe')
        log(f"Launching KiCad: {kicad_exe} {pro_path}")
        subprocess.Popen([kicad_exe, str(pro_path)],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        wait_seconds = params.get('wait_seconds', 5)
        ipc_connected, ipc_message = self._try_ipc_connect(wait_seconds, "KiCad")

        return {
            'project_path': str(pro_path),
            'launched': True,
            'ipc_connected': ipc_connected,
            'ipc_message': ipc_message,
            'ipc_enabled': self.use_ipc_api,
        }

    def handle_open_schematic_editor(self, params):
        """Launch eeschema with the schematic file for live viewing.
        Subsequent schematic edits will auto-refresh by killing and relaunching eeschema."""
        self._require_project()
        sch_path = Path(self.current_project_path) / f"{self.current_project_name}.kicad_sch"
        if not sch_path.exists():
            raise RuntimeError(f"Schematic file not found: {sch_path}")

        # Kill existing eeschema if we launched one
        if self._eeschema_proc and self._eeschema_proc.poll() is None:
            try:
                self._eeschema_proc.terminate()
                self._eeschema_proc.wait(timeout=5)
            except Exception:
                pass

        self._launch_eeschema(sch_path)

        return {
            'schematic_path': str(sch_path),
            'launched': True,
            'message': 'Schematic editor opened. It will auto-refresh after each schematic edit.',
        }

    def handle_open_pcb_editor(self, params):
        """Launch pcbnew with the PCB file, then connect via IPC."""
        self._require_project()
        pcb_path = Path(self.current_project_path) / f"{self.current_project_name}.kicad_pcb"
        if not pcb_path.exists():
            raise RuntimeError(f"PCB file not found: {pcb_path}")

        pcbnew_exe = str(Path(self.config.get('kicad_cli_path', '')).parent / 'pcbnew.exe')
        log(f"Launching pcbnew: {pcbnew_exe} {pcb_path}")
        subprocess.Popen([pcbnew_exe, str(pcb_path)],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        wait_seconds = params.get('wait_seconds', 5)
        ipc_connected, ipc_message = self._try_ipc_connect(wait_seconds, "pcbnew")

        return {
            'pcb_path': str(pcb_path),
            'launched': True,
            'ipc_connected': ipc_connected,
            'ipc_message': ipc_message,
            'ipc_enabled': self.use_ipc_api,
        }

    def handle_run_drc(self, params):
        self._require_project_or_ipc()
        # Save IPC board to disk first so kicad-cli DRC sees latest state
        if self.ipc_pcb and self.ipc_pcb.is_connected():
            self.ipc_pcb.save()

        pcb_path = self.pcb.path
        if not pcb_path and self.current_project_path:
            pcb_path = Path(self.current_project_path) / f"{self.current_project_name}.kicad_pcb"

        return self.cli.run_drc(pcb_path)

    # --- Library Search ---

    def handle_search_symbol(self, params):
        return {'results': self.symbol_lib.search(params['query'], params.get('limit', 20))}

    def handle_search_footprint(self, params):
        return {'results': self.footprint_lib.search(params['query'], params.get('limit', 20))}

    def handle_snapeda_search(self, params):
        return self.snapeda.search(params['query'], params.get('limit', 10))

    def handle_snapeda_download(self, params):
        self._require_project()
        return self.snapeda.download(params['part_url'], self.current_project_path, params.get('format', 'kicad'))

    # --- JLCPCB ---

    def handle_jlcpcb_search(self, params):
        return self.lcsc.search(params['query'], params.get('in_stock_only', True), params.get('limit', 10))

    def handle_jlcpcb_part_details(self, params):
        return self.lcsc.part_details(params['lcsc_part'])

    def handle_jlcpcb_check_bom(self, params):
        self._require_project()
        info = self.schematic.get_info()
        components = []
        for sym in info['symbols']:
            comp = {
                'reference': sym['reference'], 'value': sym['value'],
                'footprint': sym.get('footprint', ''),
                'lcsc_part': '', 'status': 'not_assigned', 'stock': 0, 'basic_part': False,
            }
            if HAS_REQUESTS:
                try:
                    sr = self.lcsc.search(f"{sym['value']} {sym.get('footprint', '')}", limit=1)
                    res = sr.get('results', [])
                    if res:
                        comp['lcsc_part'] = res[0].get('lcsc_part', '')
                        comp['stock'] = res[0].get('stock', 0)
                        comp['basic_part'] = res[0].get('basic_part', False)
                        comp['status'] = 'available' if comp['stock'] > 0 else 'low_stock'
                except Exception:
                    comp['status'] = 'unavailable'
            components.append(comp)
        return {'components': components, 'all_available': all(c['status'] == 'available' for c in components)}

    def handle_export_jlcpcb(self, params):
        self._require_project()
        project_dir = Path(self.current_project_path)
        output_dir = project_dir / 'production'
        output_dir.mkdir(exist_ok=True)

        # Gerbers
        gerber_dir = output_dir / 'gerbers'
        self.cli.export_gerbers(self.pcb.path, gerber_dir)

        gerber_zip = output_dir / f'{self.current_project_name}_gerbers.zip'
        with zipfile.ZipFile(str(gerber_zip), 'w', zipfile.ZIP_DEFLATED) as zf:
            for f in Path(gerber_dir).iterdir():
                if f.is_file():
                    zf.write(f, f.name)

        # BOM
        bom_path = output_dir / f'{self.current_project_name}_bom.csv'
        info = self.schematic.get_info()
        groups = {}
        for sym in info['symbols']:
            key = (sym['value'], sym.get('footprint', ''))
            groups.setdefault(key, []).append(sym['reference'])

        with open(str(bom_path), 'w', newline='') as f:
            w = csv.writer(f)
            w.writerow(['Comment', 'Designator', 'Footprint', 'LCSC Part #'])
            for (val, fp), refs in groups.items():
                w.writerow([val, ' '.join(sorted(refs)), fp, ''])

        # CPL
        cpl_path = output_dir / f'{self.current_project_name}_cpl.csv'
        board_info = self.pcb.get_info()
        with open(str(cpl_path), 'w', newline='') as f:
            w = csv.writer(f)
            w.writerow(['Designator', 'Mid X', 'Mid Y', 'Rotation', 'Layer'])
            for c in board_info.get('components', []):
                w.writerow([c['reference'], f"{c['position']['x']:.3f}", f"{c['position']['y']:.3f}",
                            f"{c['rotation']:.1f}", 'top' if c['side'] == 'front' else 'bottom'])

        return {'gerber_zip_path': str(gerber_zip), 'bom_csv_path': str(bom_path), 'cpl_csv_path': str(cpl_path)}


# ==============================================================
# Command Dispatch & Main Loop
# ==============================================================

HANDLERS = {
    'create_project': 'handle_create_project',
    'save': 'handle_save',
    'preview_schematic': 'handle_preview_schematic',
    'preview_pcb': 'handle_preview_pcb',
    'add_symbol': 'handle_add_symbol',
    'add_wire': 'handle_add_wire',
    'connect_pins': 'handle_connect_pins',
    'add_power_symbol': 'handle_add_power_symbol',
    'add_label': 'handle_add_label',
    'add_no_connect': 'handle_add_no_connect',
    'get_schematic_info': 'handle_get_schematic_info',
    'annotate': 'handle_annotate',
    'assign_footprints': 'handle_assign_footprints',
    'run_erc': 'handle_run_erc',
    'update_pcb_from_schematic': 'handle_update_pcb_from_schematic',
    'set_board_outline': 'handle_set_board_outline',
    'place_component': 'handle_place_component',
    'add_trace': 'handle_add_trace',
    'add_via': 'handle_add_via',
    'get_board_info': 'handle_get_board_info',
    'run_drc': 'handle_run_drc',
    'search_symbol': 'handle_search_symbol',
    'search_footprint': 'handle_search_footprint',
    'snapeda_search': 'handle_snapeda_search',
    'snapeda_download': 'handle_snapeda_download',
    'jlcpcb_search': 'handle_jlcpcb_search',
    'jlcpcb_part_details': 'handle_jlcpcb_part_details',
    'jlcpcb_check_bom': 'handle_jlcpcb_check_bom',
    'export_jlcpcb': 'handle_export_jlcpcb',
    'ipc_status': 'handle_ipc_status',
    'open_project': 'handle_open_project',
    'open_pcb_editor': 'handle_open_pcb_editor',
    'open_schematic_editor': 'handle_open_schematic_editor',
    'refresh_schematic': 'handle_refresh_schematic',
    'add_zone': 'handle_add_zone',
    'add_text': 'handle_add_text',
    'add_graphic': 'handle_add_graphic',
    'delete_items': 'handle_delete_items',
    'get_pads': 'handle_get_pads',
    'refill_zones': 'handle_refill_zones',
    'set_layer_count': 'handle_set_layer_count',
}


def respond(cmd_id, result=None, error=None):
    """Send JSON response to stdout."""
    response = {'id': cmd_id}
    if error:
        response['error'] = {'code': -1, 'message': str(error)}
    else:
        response['result'] = result or {}
    print(json.dumps(response), flush=True)


def main():
    config = {}
    if len(sys.argv) > 1:
        try:
            config = json.loads(sys.argv[1])
        except json.JSONDecodeError:
            log(f"Warning: Could not parse config: {sys.argv[1][:100]}")

    log(f"Bridge v2 starting (pcbnew={'yes' if HAS_PCBNEW else 'no'}, kipy={'yes' if HAS_KIPY else 'no'}, requests={'yes' if HAS_REQUESTS else 'no'})")
    log(f"Symbols: {config.get('kicad_symbols_path', 'not configured')}")

    # Add KiCad bin directory to DLL search path so cairosvg can find cairo-2.dll
    cli_path = config.get('kicad_cli_path', '')
    if cli_path:
        kicad_bin_dir = str(Path(cli_path).parent)
        if os.path.isdir(kicad_bin_dir):
            os.environ['PATH'] = kicad_bin_dir + os.pathsep + os.environ.get('PATH', '')
            try:
                os.add_dll_directory(kicad_bin_dir)
                log(f"Added DLL directory: {kicad_bin_dir}")
            except (OSError, AttributeError):
                pass  # add_dll_directory only available on Windows Python 3.8+

    bridge = KicadBridge(config)

    # Build symbol search index at startup for instant searches
    try:
        bridge.symbol_lib.build_index()
    except Exception as e:
        log(f"Warning: Could not build symbol index: {e}")

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue

        cmd_id = 0
        try:
            cmd = json.loads(line)
            cmd_id = cmd.get('id', 0)
            method = cmd.get('method', '')
            params = cmd.get('params', {})

            handler_name = HANDLERS.get(method)
            if not handler_name:
                respond(cmd_id, error=f"Unknown method: {method}")
                continue

            handler = getattr(bridge, handler_name)
            result = handler(params)
            respond(cmd_id, result=result)

        except json.JSONDecodeError as e:
            respond(cmd_id, error=f"Invalid JSON: {e}")
        except Exception as e:
            log(f"Error in {method if 'method' in dir() else '?'}: {traceback.format_exc()}")
            respond(cmd_id, error=str(e))

    log("Bridge stdin closed. Exiting.")


if __name__ == '__main__':
    main()
