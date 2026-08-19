#!/usr/bin/env python3
"""Fail-closed mapped CDC/RDC consistency gate for the single-edge endpoints.

The gate consumes the *same* mapped netlist, mapped SDC, top identity, and
artifact hashes carried by a vectorless-power diagnostic receipt.  A separate
per-instance analysis inventory supplies library pin semantics that cannot be
reliably inferred from standard-cell names.  The verifier re-parses the mapped
netlist and cross-checks every inventory row before tracing clock and reset
connectivity.

This is deliberately a bounded structural gate.  The external classifier and
vectorless producer are not authenticated, so a successful result remains
HOLD for comparison and release purposes.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import sys
from typing import Any


HERE = Path(__file__).resolve().parent
CONTRACT_PATH = HERE / "contract.json"
HEX64 = re.compile(r"[0-9a-f]{64}\Z")
IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_$]*\Z")
SIMPLE_SIGNAL = re.compile(
    r"[A-Za-z_][A-Za-z0-9_$]*(?:\s*\[\s*[0-9]+\s*\])?\Z")
SUMMARY_KEYS = {
    "unknown_cells", "unknown_clocks", "generated_clocks", "gated_clocks",
    "falling_clocks", "latches", "async_resets", "clock_pin_mismatches",
    "reset_pin_mismatches",
}
SDC_COMMANDS = [
    ("create_clock -name single_edge_clk -period 6.500 "
     "-waveform {0.000 3.250} [get_ports clk_i]"),
    "set_clock_uncertainty 0.250 [get_clocks single_edge_clk]",
    "set nonclock_inputs [remove_from_collection [all_inputs] [get_ports clk_i]]",
    "set_input_delay -clock single_edge_clk -min 0.100 $nonclock_inputs",
    "set_input_delay -clock single_edge_clk -max 0.500 $nonclock_inputs",
    "set_input_transition 0.050 $nonclock_inputs",
    "set_output_delay -clock single_edge_clk -min 0.100 [all_outputs]",
    "set_output_delay -clock single_edge_clk -max 0.500 [all_outputs]",
    "set_load 0.010 [all_outputs]",
    "set_min_pulse_width -high 0.500 [get_clocks single_edge_clk]",
    "set_min_pulse_width -low 0.500 [get_clocks single_edge_clk]",
]


class GateError(RuntimeError):
    """An input is incomplete, ambiguous, or violates the mapped policy."""


def canonical(value: Any) -> bytes:
    return (json.dumps(value, sort_keys=True, separators=(",", ":"),
                       ensure_ascii=True, allow_nan=False) + "\n").encode()


def sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def exact_keys(value: Any, expected: set[str], label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise GateError(f"{label} must be an object")
    actual = set(value)
    if actual != expected:
        raise GateError(
            f"{label} keys differ: missing={sorted(expected - actual)} "
            f"extra={sorted(actual - expected)}")
    return value


def unique_json(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise GateError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def parse_json(payload: bytes, label: str) -> dict[str, Any]:
    def reject_constant(value: str) -> None:
        raise GateError(f"{label} contains non-finite number {value}")

    try:
        value = json.loads(payload, object_pairs_hook=unique_json,
                           parse_constant=reject_constant)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise GateError(f"invalid {label}: {exc}") from exc
    if not isinstance(value, dict):
        raise GateError(f"{label} root must be an object")
    return value


def stable_read(path: Path, label: str) -> bytes:
    """Read one regular, single-link file without following the final symlink."""
    try:
        before = path.lstat()
    except OSError as exc:
        raise GateError(f"cannot inspect {label}: {exc}") from exc
    if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
        raise GateError(f"{label} must be a regular single-link file")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    descriptor: int | None = None
    try:
        descriptor = os.open(path, flags)
        opened = os.fstat(descriptor)
        chunks: list[bytes] = []
        while True:
            chunk = os.read(descriptor, 1024 * 1024)
            if not chunk:
                break
            chunks.append(chunk)
        after = os.fstat(descriptor)
    except OSError as exc:
        raise GateError(f"cannot read {label}: {exc}") from exc
    finally:
        if descriptor is not None:
            os.close(descriptor)
    identity = lambda row: (row.st_dev, row.st_ino, row.st_mode, row.st_nlink,
                            row.st_size, row.st_mtime_ns, row.st_ctime_ns)
    if identity(before) != identity(opened) or identity(opened) != identity(after):
        raise GateError(f"{label} changed while being read")
    return b"".join(chunks)


def safe_relative(root: Path, raw: Any, label: str) -> Path:
    if not isinstance(raw, str) or not raw or "\\" in raw:
        raise GateError(f"{label} must be a nonempty POSIX relative path")
    relative = Path(raw)
    if relative.is_absolute() or relative.as_posix() != raw or \
            any(part in ("", ".", "..") for part in relative.parts):
        raise GateError(f"unsafe {label}: {raw!r}")
    resolved_root = root.resolve(strict=True)
    candidate = resolved_root / relative
    try:
        resolved = candidate.resolve(strict=True)
    except OSError as exc:
        raise GateError(f"cannot resolve {label}: {exc}") from exc
    if resolved.parent != resolved_root and resolved_root not in resolved.parents:
        raise GateError(f"{label} escapes attempt root")
    if resolved != candidate.absolute():
        raise GateError(f"{label} uses a symlinked path")
    return resolved


def read_json(path: Path, label: str) -> tuple[dict[str, Any], bytes]:
    payload = stable_read(path, label)
    return parse_json(payload, label), payload


def digest(value: Any, label: str) -> str:
    if not isinstance(value, str) or HEX64.fullmatch(value) is None:
        raise GateError(f"{label} must be a lowercase SHA-256")
    return value


def identifier(value: Any, label: str) -> str:
    if not isinstance(value, str) or IDENT.fullmatch(value) is None:
        raise GateError(f"{label} must be an identifier")
    return value


def identifier_list(value: Any, label: str, *, nonempty: bool = False) -> list[str]:
    if not isinstance(value, list) or (nonempty and not value):
        raise GateError(f"{label} must be a{' nonempty' if nonempty else ''} list")
    result = [identifier(item, f"{label}[{index}]") for index, item in enumerate(value)]
    if len(result) != len(set(result)):
        raise GateError(f"{label} contains duplicates")
    return result


def load_contract() -> tuple[dict[str, Any], bytes]:
    contract, payload = read_json(CONTRACT_PATH, "mapped CDC/RDC contract")
    exact_keys(contract, {"schema", "status", "candidate_order", "tops",
                          "ordered_top_abi", "clock", "reset",
                          "vectorless_binding", "analysis", "decision"},
               "contract")
    if contract["schema"] != "k2_single_edge_mapped_cdc_contract_v1" or \
            contract["status"] != "DRAFT_STRUCTURAL_GATE_RELEASE_HOLD" or \
            contract["candidate_order"] != ["a2_single_edge", "a3_single_edge"] or \
            contract["tops"] != {
                "a2_single_edge": "a2_batched_iwrr_single_edge_top",
                "a3_single_edge": "a3_exact_scalar_prefix_k2_single_edge_top",
            }:
        raise GateError("contract identity or candidate topology changed")
    expected_abi = [
        ("clk_i", "input", 1), ("rst_i", "input", 1),
        ("link_enable_i", "input", 1), ("source_pending_i", "input", 16),
        ("source_accept_o", "output", 16), ("accept_count_o", "output", 2),
        ("accept_addr0_o", "output", 4), ("accept_addr1_o", "output", 4),
        ("link_valid_o", "output", 1), ("link_addr0_o", "output", 4),
        ("link_addr1_o", "output", 4), ("retire_valid_o", "output", 2),
        ("retire_addr0_o", "output", 4), ("retire_addr1_o", "output", 4),
        ("protocol_error_o", "output", 1), ("drain_idle_o", "output", 1),
    ]
    abi = contract["ordered_top_abi"]
    if not isinstance(abi, list) or len(abi) != len(expected_abi):
        raise GateError("ordered top ABI changed")
    actual_abi: list[tuple[Any, Any, Any]] = []
    for index, row in enumerate(abi):
        exact_keys(row, {"name", "direction", "width"},
                   f"contract.ordered_top_abi[{index}]")
        actual_abi.append((row["name"], row["direction"], row["width"]))
    if actual_abi != expected_abi:
        raise GateError("ordered top ABI changed")
    clock = exact_keys(contract["clock"], {
        "name", "port", "edge", "generated_clocks_allowed", "gated_clocks_allowed",
        "falling_clocks_allowed", "unknown_clocks_allowed"}, "contract.clock")
    if clock != {"name": "single_edge_clk", "port": "clk_i", "edge": "posedge",
                  "generated_clocks_allowed": False, "gated_clocks_allowed": False,
                  "falling_clocks_allowed": False, "unknown_clocks_allowed": False}:
        raise GateError("clock policy changed")
    reset = exact_keys(contract["reset"], {
        "port", "semantics", "latches_allowed", "asynchronous_controls_allowed",
        "data_cone_binding_required_without_dedicated_sync_pin"}, "contract.reset")
    if reset != {"port": "rst_i", "semantics": "SYNCHRONOUS_ACTIVE_HIGH",
                  "latches_allowed": False, "asynchronous_controls_allowed": False,
                  "data_cone_binding_required_without_dedicated_sync_pin": True}:
        raise GateError("reset policy changed")
    vectorless = exact_keys(contract["vectorless_binding"], {
        "receipt_schema", "receipt_status", "evidence_class",
        "required_artifact_roles"}, "contract.vectorless_binding")
    if vectorless["required_artifact_roles"] != [
            "mapped_netlist", "mapped_sdc", "report_power"]:
        raise GateError("vectorless artifact binding changed")
    analysis = exact_keys(contract["analysis"], {
        "schema", "accepted_origin", "allowed_instance_kinds",
        "forbidden_instance_kinds"}, "contract.analysis")
    if analysis["allowed_instance_kinds"] != [
            "combinational", "sequential", "clock_buffer"] or \
            analysis["forbidden_instance_kinds"] != [
                "latch", "clock_gate", "clock_generator", "unknown"]:
        raise GateError("mapped instance policy changed")
    decision = exact_keys(contract["decision"], {
        "success_status", "comparison_ready", "release_authority",
        "maximum_decision"}, "contract.decision")
    if decision["comparison_ready"] is not False or \
            decision["release_authority"] is not False:
        raise GateError("draft gate must remain non-release HOLD")
    return contract, payload


def strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    return re.sub(r"//[^\n]*", " ", text)


def split_top_level(raw: str, delimiter: str = ",") -> list[str]:
    result: list[str] = []
    start = 0
    stack: list[str] = []
    pairs = {")": "(", "]": "[", "}": "{"}
    quoted = False
    escaped = False
    for index, character in enumerate(raw):
        if quoted:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                quoted = False
            continue
        if character == '"':
            quoted = True
        elif character in "([{":
            stack.append(character)
        elif character in ")]}" :
            if not stack or stack.pop() != pairs[character]:
                raise GateError("unbalanced mapped-netlist expression")
        elif character == delimiter and not stack:
            result.append(raw[start:index].strip())
            start = index + 1
    if quoted or stack:
        raise GateError("unterminated mapped-netlist expression")
    result.append(raw[start:].strip())
    return [item for item in result if item]


def statements(raw: str) -> list[str]:
    result: list[str] = []
    start = 0
    depth = 0
    for index, character in enumerate(raw):
        if character == "(":
            depth += 1
        elif character == ")":
            depth -= 1
            if depth < 0:
                raise GateError("unbalanced mapped-netlist statement")
        elif character == ";" and depth == 0:
            result.append(raw[start:index].strip())
            start = index + 1
    if depth != 0 or raw[start:].strip():
        raise GateError("mapped netlist has an unterminated statement")
    return [item for item in result if item]


def expression_signals(raw: str) -> set[str]:
    without_constants = re.sub(r"(?:[0-9]+)?'[sS]?[bBoOdDhH][0-9a-fA-F_xXzZ?]+", " ", raw)
    names = re.findall(r"[A-Za-z_][A-Za-z0-9_$]*(?:\s*\[\s*[0-9]+\s*\])?",
                       without_constants)
    return {re.sub(r"\s+", "", name) for name in names}


def simple_signal(raw: str, label: str) -> str:
    value = re.sub(r"\s+", "", raw)
    if SIMPLE_SIGNAL.fullmatch(value) is None:
        raise GateError(f"{label} is not one direct net")
    return value


class Netlist:
    def __init__(self, payload: bytes, top: str):
        try:
            text = strip_comments(payload.decode("utf-8", errors="strict"))
        except UnicodeError as exc:
            raise GateError("mapped netlist is not UTF-8") from exc
        if re.search(r"(?m)^\s*`", text):
            raise GateError("mapped netlist contains unresolved preprocessor directives")
        module_pattern = re.compile(
            r"(?is)\bmodule\s+([A-Za-z_][A-Za-z0-9_$]*)\s*\((.*?)\)\s*;"
            r"(.*?)\bendmodule\b")
        modules = module_pattern.findall(text)
        if len(modules) != 1 or modules[0][0] != top:
            raise GateError("mapped netlist must contain exactly the receipt top")
        _, header, body = modules[0]
        remainder = module_pattern.sub("", text).strip()
        if remainder:
            raise GateError("mapped netlist contains material outside the exact top")
        self.top = top
        self.port_order = self._header_ports(header)
        self.port_directions: dict[str, str] = {}
        self.port_widths: dict[str, int] = {}
        self.instances: dict[str, dict[str, Any]] = {}
        self.assignments: dict[str, set[str]] = {}
        self.assignment_direct: dict[str, str | None] = {}
        self._parse_body(body)
        for required in ("clk_i", "rst_i"):
            if self.port_order.count(required) != 1 or \
                    self.port_directions.get(required) != "input":
                raise GateError(f"mapped top requires exactly one input {required}")

    @staticmethod
    def _header_ports(header: str) -> list[str]:
        names: list[str] = []
        for item in split_top_level(header):
            clean = re.sub(r"\[[^]]*\]", " ", item)
            tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_$]*", clean)
            tokens = [token for token in tokens if token not in {
                "input", "output", "inout", "wire", "logic", "reg", "tri",
                "signed", "unsigned"}]
            if not tokens:
                raise GateError("mapped top contains an unparseable port")
            names.append(tokens[-1])
        if len(names) != len(set(names)):
            raise GateError("mapped top port order contains duplicates")
        return names

    def _parse_declaration(self, statement: str) -> bool:
        match = re.fullmatch(
            r"(?is)(input|output|inout|wire|tri|reg|logic)\b\s*(.*)", statement)
        if not match:
            return False
        direction, raw = match.groups()
        width_match = re.search(r"\[\s*([0-9]+)\s*:\s*([0-9]+)\s*\]", raw)
        if "[" in raw and width_match is None:
            raise GateError("mapped top contains a nonliteral port width")
        width = (abs(int(width_match.group(1)) - int(width_match.group(2))) + 1
                 if width_match else 1)
        clean = re.sub(r"\[[^]]*\]", " ", raw)
        clean = re.sub(r"\b(?:wire|tri|reg|logic|signed|unsigned)\b", " ", clean)
        for item in split_top_level(clean):
            names = re.findall(r"[A-Za-z_][A-Za-z0-9_$]*", item.split("=", 1)[0])
            if len(names) != 1:
                raise GateError("mapped netlist declaration is ambiguous")
            name = names[0]
            if direction in ("input", "output", "inout"):
                if name not in self.port_order or name in self.port_directions:
                    raise GateError("mapped top has duplicate or undeclared port declaration")
                self.port_directions[name] = direction
                self.port_widths[name] = width
        return True

    def _parse_body(self, body: str) -> None:
        for statement in statements(body):
            if self._parse_declaration(statement):
                continue
            assign = re.fullmatch(r"(?is)assign\s+(.+?)\s*=\s*(.+)", statement)
            if assign:
                target = simple_signal(assign.group(1), "continuous-assignment target")
                if target in self.assignments:
                    raise GateError(f"multiply driven assignment net {target}")
                refs = expression_signals(assign.group(2))
                self.assignments[target] = refs
                direct = re.sub(r"\s+", "", assign.group(2))
                self.assignment_direct[target] = direct if SIMPLE_SIGNAL.fullmatch(direct) else None
                continue
            instance = re.fullmatch(
                r"(?is)([A-Za-z_][A-Za-z0-9_$]*)\s+"
                r"([A-Za-z_][A-Za-z0-9_$]*)\s*\((.*)\)", statement)
            if not instance:
                raise GateError("mapped netlist contains unsupported behavioral or primitive syntax")
            cell, name, connections_raw = instance.groups()
            if name in self.instances:
                raise GateError(f"duplicate mapped instance {name}")
            connections: dict[str, str] = {}
            for connection in split_top_level(connections_raw):
                pin = re.fullmatch(
                    r"\.([A-Za-z_][A-Za-z0-9_$]*)\s*\((.*)\)", connection,
                    flags=re.S)
                if not pin or pin.group(1) in connections:
                    raise GateError(f"{name} requires unique named pin connections")
                connections[pin.group(1)] = pin.group(2).strip()
            if not connections:
                raise GateError(f"{name} has no mapped pin connections")
            self.instances[name] = {"cell": cell, "connections": connections}
        if set(self.port_order) != set(self.port_directions):
            raise GateError("mapped top port declarations are incomplete")


def validate_top_abi(netlist: Netlist, contract: dict[str, Any]) -> None:
    expected = contract["ordered_top_abi"]
    expected_order = [row["name"] for row in expected]
    if netlist.port_order != expected_order:
        raise GateError("mapped top ordered ABI differs")
    for row in expected:
        name = row["name"]
        if netlist.port_directions.get(name) != row["direction"] or \
                netlist.port_widths.get(name) != row["width"]:
            raise GateError(f"mapped top ABI direction/width differs: {name}")


def artifact_payload(attempt: Path, artifacts: dict[str, Any], role: str) -> tuple[bytes, str]:
    if role not in artifacts:
        raise GateError(f"vectorless receipt lacks artifact role {role}")
    row = exact_keys(artifacts[role], {"path", "sha256", "size_bytes"},
                     f"vectorless artifact {role}")
    expected_sha = digest(row["sha256"], f"{role}.sha256")
    if type(row["size_bytes"]) is not int or row["size_bytes"] < 0:
        raise GateError(f"{role}.size_bytes must be a nonnegative integer")
    path = safe_relative(attempt, row["path"], f"{role}.path")
    payload = stable_read(path, f"vectorless {role}")
    if len(payload) != row["size_bytes"] or sha256(payload) != expected_sha:
        raise GateError(f"vectorless {role} bytes differ from receipt")
    return payload, expected_sha


def validate_vectorless_receipt(attempt: Path, contract: dict[str, Any]
                                ) -> tuple[dict[str, Any], bytes, dict[str, bytes], dict[str, str]]:
    receipt_path = safe_relative(attempt, "diagnostic-receipt.json",
                                 "vectorless receipt path")
    receipt, receipt_payload = read_json(receipt_path, "vectorless receipt")
    policy = contract["vectorless_binding"]
    candidate = receipt.get("candidate")
    if candidate not in contract["candidate_order"] or \
            receipt.get("top") != contract["tops"].get(candidate) or \
            receipt.get("schema") != policy["receipt_schema"] or \
            receipt.get("status") != policy["receipt_status"] or \
            receipt.get("evidence_class") != policy["evidence_class"]:
        raise GateError("vectorless receipt candidate/top/schema/status differs")
    execution = receipt.get("execution")
    if not isinstance(execution, dict) or \
            type(execution.get("exit_code")) is not int or \
            execution["exit_code"] != 0:
        raise GateError("vectorless receipt does not bind a zero-exit execution")
    artifacts = receipt.get("artifacts")
    if not isinstance(artifacts, dict) or not all(
            role in artifacts for role in policy["required_artifact_roles"]):
        raise GateError("vectorless artifact ledger is incomplete")
    if receipt.get("complete_artifact_ledger_sha256") != sha256(canonical(artifacts)):
        raise GateError("vectorless artifact ledger SHA differs")
    payloads: dict[str, bytes] = {}
    hashes: dict[str, str] = {}
    for role in policy["required_artifact_roles"]:
        payloads[role], hashes[role] = artifact_payload(attempt, artifacts, role)
    return receipt, receipt_payload, payloads, hashes


def validate_sdc(payload: bytes, contract: dict[str, Any]) -> None:
    try:
        text = strip_comments(payload.decode("utf-8", errors="strict"))
    except UnicodeError as exc:
        raise GateError("mapped SDC is not UTF-8") from exc
    forbidden = re.compile(
        r"(?i)\b(?:create_generated_clock|set_clock_groups|set_false_path|"
        r"set_multicycle_path|set_disable_timing|negedge|falling_edge|clock_fall)\b")
    if forbidden.search(text):
        raise GateError("mapped SDC contains generated/falling clock or CDC exception")
    active_lines = [re.sub(r"\s+", " ", line.strip())
                    for line in text.splitlines()
                    if line.strip() and not line.lstrip().startswith("#")]
    clock_count = sum(line.startswith("create_clock ") for line in active_lines)
    if clock_count != 1:
        raise GateError("mapped SDC must create exactly one primary clock")
    clock = contract["clock"]
    command = active_lines[0]
    if re.search(rf"(?:^|\s)-name\s+{re.escape(clock['name'])}(?:\s|$)", command) is None or \
            re.search(rf"\[get_ports\s+\{{?\s*{re.escape(clock['port'])}\s*\}}?\]",
                      command) is None:
        raise GateError("mapped SDC primary clock name/target mismatch")
    if active_lines != SDC_COMMANDS:
        raise GateError("mapped SDC command set/order/value differs from vectorless policy")


def parse_analysis(document: dict[str, Any], contract: dict[str, Any],
                   receipt: dict[str, Any], receipt_sha: str,
                   artifact_hashes: dict[str, str]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    exact_keys(document, {
        "schema", "origin", "candidate", "top", "vectorless_receipt_sha256",
        "mapped_netlist_sha256", "mapped_sdc_sha256",
        "vectorless_power_report_sha256", "analyzer", "clock", "reset",
        "instances", "summary"}, "analysis")
    policy = contract["analysis"]
    if document["schema"] != policy["schema"] or \
            document["origin"] != policy["accepted_origin"] or \
            document["candidate"] != receipt["candidate"] or \
            document["top"] != receipt["top"] or \
            document["vectorless_receipt_sha256"] != receipt_sha or \
            document["mapped_netlist_sha256"] != artifact_hashes["mapped_netlist"] or \
            document["mapped_sdc_sha256"] != artifact_hashes["mapped_sdc"] or \
            document["vectorless_power_report_sha256"] != artifact_hashes["report_power"]:
        raise GateError("analysis is not bound to the exact vectorless top/artifacts")
    analyzer = exact_keys(document["analyzer"], {"name", "version", "sha256"},
                          "analysis.analyzer")
    if not isinstance(analyzer["name"], str) or not analyzer["name"].strip() or \
            not isinstance(analyzer["version"], str) or not analyzer["version"].strip():
        raise GateError("analysis analyzer identity is incomplete")
    digest(analyzer["sha256"], "analysis.analyzer.sha256")
    if document["clock"] != contract["clock"] or \
            document["reset"] != contract["reset"]:
        raise GateError("analysis clock/reset policy mismatch")
    summary = exact_keys(document["summary"], SUMMARY_KEYS, "analysis.summary")
    if any(type(value) is not int or value != 0 for value in summary.values()):
        raise GateError("analysis summary contains a nonzero or invalid CDC/RDC class")
    instances = document["instances"]
    if not isinstance(instances, list) or not instances:
        raise GateError("analysis instances must be a nonempty list")
    return instances, analyzer


def classify_instances(netlist: Netlist, rows: list[dict[str, Any]],
                       contract: dict[str, Any]) -> dict[str, dict[str, Any]]:
    classified: dict[str, dict[str, Any]] = {}
    allowed = set(contract["analysis"]["allowed_instance_kinds"])
    forbidden = set(contract["analysis"]["forbidden_instance_kinds"])
    for index, raw in enumerate(rows):
        label = f"analysis.instances[{index}]"
        if not isinstance(raw, dict):
            raise GateError(f"{label} must be an object")
        name = identifier(raw.get("instance"), f"{label}.instance")
        cell = identifier(raw.get("cell"), f"{label}.cell")
        kind = raw.get("kind")
        if name in classified:
            raise GateError(f"duplicate analysis instance {name}")
        if kind in forbidden:
            raise GateError(f"forbidden mapped instance kind {kind}: {name}")
        if kind not in allowed:
            raise GateError(f"unknown mapped instance kind {kind}: {name}")
        actual = netlist.instances.get(name)
        if actual is None or actual["cell"] != cell:
            raise GateError(f"analysis instance/cell differs from mapped netlist: {name}")
        if kind == "combinational":
            exact_keys(raw, {"instance", "cell", "kind", "input_pins", "output_pins"},
                       label)
        elif kind == "clock_buffer":
            exact_keys(raw, {"instance", "cell", "kind", "input_pins", "output_pins",
                             "clock_input_pin", "clock_output_pin", "inverting"}, label)
        else:
            exact_keys(raw, {"instance", "cell", "kind", "input_pins", "output_pins",
                             "clock_pin", "clock_edge", "data_pins",
                             "async_control_pins", "synchronous_reset_pins",
                             "reset_source"}, label)
        inputs = identifier_list(raw["input_pins"], f"{label}.input_pins", nonempty=True)
        outputs = identifier_list(raw["output_pins"], f"{label}.output_pins", nonempty=True)
        if set(inputs) & set(outputs) or set(inputs + outputs) != set(actual["connections"]):
            raise GateError(f"{name} classified pins differ from mapped connections")
        row = dict(raw)
        row["input_pins"] = inputs
        row["output_pins"] = outputs
        if kind == "clock_buffer":
            clock_input = identifier(raw["clock_input_pin"],
                                     f"{label}.clock_input_pin")
            clock_output = identifier(raw["clock_output_pin"],
                                      f"{label}.clock_output_pin")
            if type(raw["inverting"]) is not bool or \
                    clock_input not in inputs or clock_output not in outputs or \
                    len(inputs) != 1 or len(outputs) != 1:
                raise GateError(f"clock-buffer pin classification mismatch: {name}")
            row["clock_input_pin"] = clock_input
            row["clock_output_pin"] = clock_output
        elif kind == "sequential":
            clock_pin = identifier(raw["clock_pin"], f"{label}.clock_pin")
            data_pins = identifier_list(raw["data_pins"], f"{label}.data_pins",
                                        nonempty=True)
            async_pins = identifier_list(raw["async_control_pins"],
                                         f"{label}.async_control_pins")
            sync_pins = identifier_list(raw["synchronous_reset_pins"],
                                        f"{label}.synchronous_reset_pins")
            categories = [[clock_pin], data_pins, async_pins, sync_pins]
            flattened = [pin for category in categories for pin in category]
            if len(flattened) != len(set(flattened)) or set(flattened) != set(inputs):
                raise GateError(f"clock/reset/data pin classification mismatch: {name}")
            if raw["clock_edge"] != "posedge":
                raise GateError(f"falling or unknown sequential clock edge: {name}")
            if async_pins:
                raise GateError(f"asynchronous reset/control pins are forbidden: {name}")
            if raw["reset_source"] != contract["reset"]["port"]:
                raise GateError(f"reset source mismatch: {name}")
            row["clock_pin"] = clock_pin
            row["data_pins"] = data_pins
            row["async_control_pins"] = async_pins
            row["synchronous_reset_pins"] = sync_pins
        classified[name] = row
    missing = set(netlist.instances) - set(classified)
    extra = set(classified) - set(netlist.instances)
    if missing or extra:
        raise GateError(
            f"mapped instance inventory differs: missing={sorted(missing)} extra={sorted(extra)}")
    # A cell type may not silently change kind or pin semantics across instances.
    cell_signatures: dict[str, tuple[Any, ...]] = {}
    for row in classified.values():
        signature = (row["kind"], tuple(row["input_pins"]), tuple(row["output_pins"]),
                     row.get("clock_pin"), row.get("clock_edge"),
                     tuple(row.get("data_pins", [])),
                     tuple(row.get("async_control_pins", [])),
                     tuple(row.get("synchronous_reset_pins", [])),
                     row.get("clock_input_pin"), row.get("clock_output_pin"),
                     row.get("inverting"))
        prior = cell_signatures.setdefault(row["cell"], signature)
        if prior != signature:
            raise GateError(f"cell classification changes between instances: {row['cell']}")
    return classified


def build_dependencies(netlist: Netlist, classified: dict[str, dict[str, Any]]
                       ) -> tuple[dict[str, set[str]], dict[str, tuple[str, str]]]:
    dependencies = {target: set(refs) for target, refs in netlist.assignments.items()}
    drivers: dict[str, tuple[str, str]] = {}
    for target in netlist.assignments:
        if netlist.port_directions.get(target.split("[", 1)[0]) == "input":
            raise GateError(f"mapped top input is internally driven: {target}")
        drivers[target] = ("assign", target)
    for name, row in classified.items():
        actual = netlist.instances[name]
        input_refs = set()
        for pin in row["input_pins"]:
            input_refs.update(expression_signals(actual["connections"][pin]))
        for pin in row["output_pins"]:
            target = simple_signal(actual["connections"][pin], f"{name}.{pin} output")
            if netlist.port_directions.get(target.split("[", 1)[0]) == "input":
                raise GateError(f"mapped top input is internally driven: {target}")
            if target in drivers:
                raise GateError(f"multiply driven mapped net {target}")
            drivers[target] = ("instance", name)
            if row["kind"] in ("combinational", "clock_buffer"):
                dependencies[target] = set(input_refs)
    return dependencies, drivers


def reaches(dependencies: dict[str, set[str]], start: str, target: str) -> bool:
    pending = [start]
    seen: set[str] = set()
    while pending:
        signal = pending.pop()
        if signal == target:
            return True
        if signal in seen:
            continue
        seen.add(signal)
        pending.extend(dependencies.get(signal, set()) - seen)
    return False


def trace_clock(netlist: Netlist, classified: dict[str, dict[str, Any]],
                drivers: dict[str, tuple[str, str]], start: str, root: str) -> None:
    signal = start
    seen: set[str] = set()
    while signal != root:
        if signal in seen:
            raise GateError("clock path contains a cycle")
        seen.add(signal)
        driver = drivers.get(signal)
        if driver is None:
            raise GateError(f"unknown clock source for {start}: stopped at {signal}")
        driver_kind, name = driver
        if driver_kind == "assign":
            direct = netlist.assignment_direct.get(signal)
            if direct is None:
                raise GateError(f"generated or gated clock expression drives {signal}")
            signal = direct
            continue
        row = classified[name]
        if row["kind"] != "clock_buffer":
            raise GateError(f"generated or gated clock cell {name} drives {signal}")
        if row["inverting"]:
            raise GateError(f"falling/inverted clock buffer {name} drives {signal}")
        actual = netlist.instances[name]
        signal = simple_signal(actual["connections"][row["clock_input_pin"]],
                               f"{name} clock-buffer input")


def validate_clock_reset(netlist: Netlist, classified: dict[str, dict[str, Any]],
                         contract: dict[str, Any]) -> dict[str, int]:
    dependencies, drivers = build_dependencies(netlist, classified)
    clock_root = contract["clock"]["port"]
    reset_root = contract["reset"]["port"]
    sequential = 0
    clock_buffers = 0
    for name, row in classified.items():
        if row["kind"] == "clock_buffer":
            clock_buffers += 1
        if row["kind"] != "sequential":
            continue
        sequential += 1
        actual = netlist.instances[name]
        clock_net = simple_signal(actual["connections"][row["clock_pin"]],
                                  f"{name} clock pin")
        if clock_net == reset_root:
            raise GateError(f"reset drives clock pin for {name}")
        trace_clock(netlist, classified, drivers, clock_net, clock_root)
        sync_pins = row["synchronous_reset_pins"]
        if sync_pins:
            for pin in sync_pins:
                reset_net = simple_signal(actual["connections"][pin],
                                          f"{name}.{pin} synchronous reset")
                if not reaches(dependencies, reset_net, reset_root):
                    raise GateError(f"synchronous reset pin does not trace to rst_i: {name}.{pin}")
        else:
            for pin in row["data_pins"]:
                refs = expression_signals(actual["connections"][pin])
                if not refs or not any(reaches(dependencies, ref, reset_root) for ref in refs):
                    raise GateError(f"sequential data cone is not reset-bound: {name}.{pin}")
    if sequential == 0:
        raise GateError("mapped design contains no classified sequential cells")
    return {"instance_count": len(classified), "sequential_count": sequential,
            "clock_buffer_count": clock_buffers}


def write_exclusive(path: Path, document: dict[str, Any]) -> None:
    payload = canonical(document)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    descriptor: int | None = None
    try:
        descriptor = os.open(path, flags, 0o600)
        offset = 0
        while offset < len(payload):
            offset += os.write(descriptor, payload[offset:])
        os.fsync(descriptor)
    except OSError as exc:
        raise GateError(f"cannot create output exclusively: {exc}") from exc
    finally:
        if descriptor is not None:
            os.close(descriptor)


def verify(attempt_root: Path, analysis_path: Path, output: Path | None = None
           ) -> dict[str, Any]:
    contract, contract_payload = load_contract()
    attempt = attempt_root.resolve(strict=True)
    if not attempt.is_dir() or attempt_root.is_symlink():
        raise GateError("attempt root must be a real directory")
    receipt, receipt_payload, artifacts, artifact_hashes = validate_vectorless_receipt(
        attempt, contract)
    validate_sdc(artifacts["mapped_sdc"], contract)
    netlist = Netlist(artifacts["mapped_netlist"], receipt["top"])
    validate_top_abi(netlist, contract)
    analysis_file = safe_relative(attempt, analysis_path.as_posix(), "analysis path")
    analysis, analysis_payload = read_json(analysis_file, "mapped CDC/RDC analysis")
    rows, analyzer = parse_analysis(
        analysis, contract, receipt, sha256(receipt_payload), artifact_hashes)
    classified = classify_instances(netlist, rows, contract)
    counts = validate_clock_reset(netlist, classified, contract)
    decision = contract["decision"]
    result = {
        "schema": "k2_single_edge_mapped_cdc_qualification_v1",
        "status": decision["success_status"],
        "candidate": receipt["candidate"],
        "top": receipt["top"],
        "clock": contract["clock"],
        "reset": contract["reset"],
        "contract_sha256": sha256(contract_payload),
        "vectorless_receipt_sha256": sha256(receipt_payload),
        "mapped_netlist_sha256": artifact_hashes["mapped_netlist"],
        "mapped_sdc_sha256": artifact_hashes["mapped_sdc"],
        "vectorless_power_report_sha256": artifact_hashes["report_power"],
        "analysis_sha256": sha256(analysis_payload),
        "analyzer": analyzer,
        "structural_counts": counts,
        "checked_fail_closed_classes": sorted(SUMMARY_KEYS),
        "comparison_ready": decision["comparison_ready"],
        "release_authority": decision["release_authority"],
        "maximum_decision": decision["maximum_decision"],
    }
    if output is not None:
        write_exclusive(output, result)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--attempt-root", type=Path, required=True)
    parser.add_argument("--analysis", type=Path,
                        default=Path("mapped-cdc-analysis.json"))
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        result = verify(args.attempt_root, args.analysis, args.output)
        print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
        print("K2_SINGLE_EDGE_MAPPED_CDC_RDC_PASS "
              f"candidate={result['candidate']} comparison_ready=false release=false")
        return 0
    except (GateError, OSError, ValueError) as exc:
        print(f"K2_SINGLE_EDGE_MAPPED_CDC_RDC_FAIL reason={exc}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
